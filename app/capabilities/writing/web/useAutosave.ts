/**
 * The scene autosave (W4 Task 12) — the WP0b semantics the backend contract
 * expects (`docs/superpowers/specs/2026-10-25-wp0b-autosave-design.md`),
 * re-owned for prose scenes: the chapter is the grouping shell now, the body
 * lives on the scene, and the PUT is the scene's own door.
 *
 * Debounced save that tells the truth about the answer: a refused or failed
 * write is `failed` — named beside the text — and the body it carried stays
 * in memory, so the next keystroke or a retry lands it. Success, and only
 * success, is `saved`. The endpoint is idempotent, so a duplicate flush costs
 * nothing. Writes are serialized: a flush that arrives while one is on the
 * wire waits for it and then carries the latest body — two overlapping PUTs
 * could answer out of order and let the older text win the server row.
 *
 * The status is the four-state vocabulary the one shell store speaks
 * (`saveStatus.ts`): `saving` covers the whole engaged window — the debounce
 * and the wire alike — so the leave guards can tell „nothing to lose"
 * (`idle`/`saved`) from „words only in the browser" (`saving`/`failed`).
 * A failure survives further keystrokes (no flicker); only a flushed success
 * clears it. The hook mirrors its status into the store for the chrome's
 * three faces and rests the store at idle when it goes away.
 *
 * Ownership: the hook lives at the page (WorkspacePage), not the editor —
 * its lifetime matches the page, and the leave guards (scene switch, the
 * router blocker, the unload prompt) sit next to the paths that change the
 * selection. The editor only feeds `schedule`; the page flushes before it
 * lets a leave through.
 *
 * Two tabs, one scene (the W4 finding #896): the PUT carries the prose stamp
 * the editor's document was initialized from (`SceneRead.body_version`), and
 * the server refuses a stamp that moved — another tab saved first — as a
 * 409. The hook names that `conflict`, keeps the draft in memory (never
 * adopting the other tab's copy, which would let the stale body win on the
 * next keystroke), and offers ONE door: `overwrite`, the explicit
 * unconditional write. A landed save adopts the response's stamp, so the
 * guard follows the prose rather than a title edit. The stamp is captured
 * when the editor re-initializes (`documentEpoch`: a scene change or the
 * zen swap's fresh read), never on an ordinary refetch — that is the same
 * race one tab later.
 */
import { useCallback, useEffect, useRef, useState } from "react";

import { client } from "@shell/lib/api/client";
import { setSaveStatus, unsavedStatus, type SaveStatus } from "@shell/lib/saveStatus";

import { writeSceneRowInCache } from "./structure";
import { invalidateSceneReads, invalidateSceneVersionReads } from "./workspace";

import { createDraftCapture, type DraftCapture, type DraftStatus } from "./draftCapture";
import {
  acknowledgeDraft,
  closeDraftSession,
  discardDraft,
  openDraftSession,
  readDraftPolicy,
  type DraftSnapshot,
} from "./draftStore";
import { queueCleanup } from "./recoveryPrepare";

/** The debounce window. Exported so a test that must prove „past the
 *  debounce, nothing happened" waits on this constant instead of a copy of
 *  its value: change the window and the test follows it. */
export const AUTOSAVE_DELAY_MS = 800;

/** `stale` is an answer addressed to an attempt that is no longer the page's:
 *  the draft was discarded or the hook went away. It is neither a save nor a
 *  failure to ask the user about. */
export type FlushOutcome = "clean" | "saved" | "failed" | "stale";

export type { DraftStatus };

/** The captures whose cleanup operations may still need their owner.
 *
 *  A retired capture (and the last manuscript snapshot it holds) must not be
 *  kept forever, yet a cleanup retry has to run through the owning capture
 *  so its failure set clears on success. This registry retains a capture
 *  only while a cleanup operation for its session is outstanding; a retired
 *  capture with no outstanding operation is released. */
export class CleanupOwners {
  readonly #captures = new Map<string, DraftCapture>();
  readonly #outstanding = new Map<string, number>();
  #current: DraftCapture | null = null;

  /** A capture opened for the session — the current editor's own. */
  opened(sessionId: string, capture: DraftCapture): void {
    this.#captures.set(sessionId, capture);
    this.#current = capture;
  }

  /** The editor's current capture changed (a new scene, the protection
   *  re-opened, or the capture closed): no longer the current owner. */
  current(capture: DraftCapture | null): void {
    this.#current = capture;
  }

  /** The capture that still owns the session's cleanup, if retained. */
  owner(sessionId: string): DraftCapture | null {
    return this.#captures.get(sessionId) ?? null;
  }

  /** A cleanup operation for the session is outstanding; keep its owner
   *  until the operation settles. */
  retain(sessionId: string, capture?: DraftCapture | null): void {
    this.#outstanding.set(sessionId, (this.#outstanding.get(sessionId) ?? 0) + 1);
    if (capture && !this.#captures.has(sessionId)) this.#captures.set(sessionId, capture);
  }

  /** One outstanding cleanup operation resolved (or was retired with its
   *  copies): release the capture once no operation needs it and it is no
   *  longer the editor's current one. */
  settled(sessionId: string): void {
    const count = this.#outstanding.get(sessionId) ?? 0;
    if (count > 1) {
      this.#outstanding.set(sessionId, count - 1);
      return;
    }
    this.#outstanding.delete(sessionId);
    this.retired(sessionId);
  }

  /** The session's capture was retired: release it unless a cleanup
   *  operation is still outstanding. */
  retired(sessionId: string): void {
    if (this.#outstanding.has(sessionId)) return;
    const capture = this.#captures.get(sessionId);
    if (capture !== undefined && capture !== this.#current) this.#captures.delete(sessionId);
  }

  /** How many captures the registry still holds (for the unit test). */
  get retained(): number {
    return this.#captures.size;
  }
}

/** Whether the recovery store still holds the copy's registration: a
 *  confirmed disable/purge moves or switches off the policy, and the copy
 *  cannot remain. A policy read that fails leaves the retry standing. */
async function cleanupRetired(snapshot: DraftSnapshot): Promise<boolean | null> {
  const policy = await readDraftPolicy().catch(() => null);
  if (policy === null) return null;
  return !policy.enabled || policy.policyEpoch !== snapshot.policyEpoch;
}

/** A landed save's acknowledgement: through the owning capture when there is
 *  one, with a queued retry through the same owner on a refusal. A refused
 *  or invalidated copy is retired instead of retrying against a removed
 *  writer forever. */
function acknowledgeLanded(
  owners: CleanupOwners,
  snapshot: DraftSnapshot,
  owner: DraftCapture | null,
): void {
  const first = owner ? owner.acknowledge(snapshot) : acknowledgeDraft(snapshot);
  void first.then((ok) => {
    if (ok) return;
    owners.retain(snapshot.sessionId, owner);
    queueCleanup(async () => {
      if (await cleanupRetired(snapshot) === true) {
        owners.settled(snapshot.sessionId);
        return true;
      }
      const current = owners.owner(snapshot.sessionId);
      const retried = current ? await current.acknowledge(snapshot) : await acknowledgeDraft(snapshot);
      if (retried) owners.settled(snapshot.sessionId);
      return retried;
    });
  });
}

/** The discard's cleanup retry: the owning capture first (its failure set
 *  clears on success), then the store directly when the owner is gone or
 *  stopped. A confirmed purge retires the task: the copy cannot remain. */
function discardUnlanded(
  owners: CleanupOwners,
  snapshot: DraftSnapshot,
  owner: DraftCapture | null,
): void {
  owners.retain(snapshot.sessionId, owner);
  queueCleanup(async () => {
    if (await cleanupRetired(snapshot) === true) {
      owners.settled(snapshot.sessionId);
      return true;
    }
    const current = owners.owner(snapshot.sessionId);
    const ok = (current ? await current.discard(snapshot) : false) || (await discardDraft(snapshot));
    if (ok) owners.settled(snapshot.sessionId);
    return ok;
  });
}

type PendingLockEntry = { scene: string; release: () => void };

/** Let go of the pending-edit lock, if one is held. */
function releasePendingLock(lock: { current: PendingLockEntry | null }): void {
  const entry = lock.current;
  if (entry === null) return;
  lock.current = null;
  entry.release();
}

/** Take the per-scene pending-edit lock for the pending lifetime; a
 *  browser without the Locks API (or a refused request) simply holds none. */
function acquirePendingLock(lock: { current: PendingLockEntry | null }, scene: string): void {
  const locks = typeof navigator === "undefined" ? undefined : navigator.locks;
  if (!locks || lock.current?.scene === scene) return;
  releasePendingLock(lock);
  let release!: () => void;
  const entry: PendingLockEntry = { scene, release: () => release?.() };
  lock.current = entry;
  void locks.request(`narrare-writing-pending:${scene}`, () => new Promise<void>((resolve) => {
    release = resolve;
    // Released before the lock was granted: let go at once.
    if (lock.current !== entry) resolve();
  })).catch(() => {});
}

export interface Autosave {
  status: SaveStatus;
  /** The one question every leave guard asks (unsavedStatus). */
  unsaved: boolean;
  /** The last write was refused because another tab moved the prose. The
   *  body stays in memory; only `overwrite` can land it. */
  conflict: boolean;
  /** Hand the latest body to the debounce; the wire waits out the window. */
  schedule: (body: string) => void;
  /** Settle the latest draft now — the leave paths await this. */
  flush: () => Promise<FlushOutcome>;
  /** The conflict face's one door: write the held body unconditionally. */
  overwrite: () => Promise<FlushOutcome>;
  /** Drop the unsaved draft: the user chose to leave it behind. */
  discard: () => void;
  /** The prose stamp the LIVE document was initialized from — advanced only
   *  by this hook's own landed save, never by a background refetch. A split
   *  carries THIS value as its compare-and-swap guard: the cache row may
   *  already name another writer's stamp while the draft is still the old
   *  document. */
  documentVersion: () => string | null;
  /** The same conflict truth as `conflict`, readable in the same tick a
   *  flush settles — before React has necessarily re-rendered the object
   *  this hook returned. The split confirm reads it after `await flush()`. */
  documentConflict: () => boolean;
  /** Local draft protection on this device: pending → protected (stored
   *  within bounds) or degraded (refused, stalled or storage missing).
   *  Independent of the server save status. */
  localStatus: DraftStatus;
  currentText: () => string | null;
}

export function useAutosave(
  sceneId: string | null,
  chapterId: string | null,
  novelId: string | null,
  bodyVersion: string | null = null,
  documentEpoch: string = "",
  /** The writer's own names for the registration — the offline reader's
   *  card names the book and scene; read at open time, never an effect
   *  dependency (a rename is not a new session). */
  names: { book?: string | undefined; scene?: string | undefined } = {},
): Autosave {
  const [status, setStatus] = useState<SaveStatus>("idle");
  const [conflict, setConflict] = useState(false);
  const [localStatus, setLocalStatus] = useState<DraftStatus>("pending");
  const namesRef = useRef(names);
  namesRef.current = names;
  // The reader's switch writes this key; the editor's capture follows it.
  const [policyTick, setPolicyTick] = useState(0);
  useEffect(() => {
    const refresh = (event: StorageEvent) => {
      if (event.key === "writing-policy") setPolicyTick(t => t + 1);
    };
    window.addEventListener("storage", refresh);
    return () => window.removeEventListener("storage", refresh);
  }, []);
  // The same truth as `conflict`, readable in the same tick a flush settles:
  // the page's split confirm asks it synchronously after `await flush()`,
  // before React has necessarily re-rendered the hook's returned object.
  const conflictRef = useRef(false);
  const timer = useRef<number | null>(null);
  // The body awaiting the wire. Replaced, never patched in place — a newer
  // body mid-flight is a new attempt, and the reference tells them apart.
  const pending = useRef<string | null>(null);
  // Bumped when the draft is dropped (or retired at a document
  // re-initialization) or the hook goes away: an answer that lands after
  // that belongs to an attempt nobody is waiting for.
  const generation = useRef(0);
  // The conflict face's one shot: the next write ignores the stamp — the
  // explicit overwrite — then the guard resumes from the landed answer.
  const overwriteNext = useRef(false);
  // The prose stamp the document was initialized from, captured when the
  // editor re-initializes — a scene change or the zen swap's fresh read —
  // and advanced only by this hook's landed saves. It is deliberately NOT
  // re-read on an ordinary prop change: a background refetch after another
  // tab's save must not hand the stale document the newer stamp.
  // The capture mirror: session identity changes with the document key, so a
  // scene switch or undo opens a fresh binding and the old writer is closed
  // out. Disabled policy or unavailable storage degrades protection without
  // touching the server save.
  const documentKey = `${sceneId ?? "none"}:${documentEpoch}`;
  // The document key the reset effect below last saw: initialization
  // records the first key, so the effect fires only on a later change —
  // exactly the renders where the stamp block above retired a draft.
  const retiredKey = useRef(documentKey);
  const stamp = useRef<{ key: string; version: string | null }>({
    key: documentKey,
    version: bodyVersion,
  });
  // The per-scene pending-edit Web Lock: held for the whole time a draft
  // waits — debounce, in-flight PUT, failed save — and released exactly when
  // pending clears (save success, explicit discard, document change). The
  // recovery reader queries the lock of its target scene before applying and
  // refuses while one is held; a closed tab's lock dies with the page.
  const pendingLock = useRef<PendingLockEntry | null>(null);
  if (stamp.current.key !== documentKey) {
    stamp.current = { key: documentKey, version: bodyVersion };
    // Retire the old document's draft with its stamp: a body typed into
    // the pre-accept (or pre-undo) document must never be written under
    // the stamp the re-initialized document just adopted — the CAS would
    // pass and the typed body would silently overwrite what the accept
    // or undo landed. The new document starts with nothing pending;
    // in-flight answers belong to the retired generation.
    pending.current = null;
    releasePendingLock(pendingLock);
    overwriteNext.current = false;
    generation.current += 1;
    if (timer.current !== null) {
      clearTimeout(timer.current);
      timer.current = null;
    }
  }
  const capture = useRef<DraftCapture | null>(null);
  // The session's capture, retained only while a cleanup operation for it
  // is outstanding: retries run through the OWNING capture so its failure
  // set resolves on success, and retired clean captures are released.
  const owners = useRef<CleanupOwners>(new CleanupOwners());
  const latest = useRef<string | null>(null);
  const snapshot = useRef<DraftSnapshot | null>(null);
  const edit = useRef(0);
  // documentKey and policyTick are deliberate re-run keys, not values the
  // body reads — an epoch change (zen swap, undo re-init) retires the old
  // document's capture with it, and the protection switch (a storage
  // event away) re-opens it.
  const documentKeyRef = useRef(documentKey);
  // biome-ignore lint/correctness/useExhaustiveDependencies: documentKey and policyTick are deliberate re-run keys, not values the body reads — an epoch change (zen swap, undo re-init) retires the old document's capture with it, and the protection switch (a storage event away) re-opens it.
  useEffect(() => {
    let retired = false;
    let openedSessionId: string | null = null;
    // The export text is cleared only when the DOCUMENT changes — a
    // policy flip (the reader's switch) keeps the unsaved words
    // exportable, and the recaptured pending restores them when the
    // protection returns.
    const documentChanged = documentKeyRef.current !== documentKey;
    documentKeyRef.current = documentKey;
    if (documentChanged) {
      latest.current = null;
      snapshot.current = null;
    }
    setLocalStatus("pending");
    if (sceneId && novelId) {
      const timeout = setTimeout(() => setLocalStatus("degraded"), 1000);
      void (async () => {
        // The protection switch is the reader's; the editor follows it.
        // A switched-off policy names itself — never as a broken store.
        const policy = await readDraftPolicy();
        if (retired) return;
        if (!policy.enabled) {
          clearTimeout(timeout);
          setLocalStatus("off");
          return;
        }
        const session = await openDraftSession(novelId, sceneId, namesRef.current);
        if (retired) return session ? closeDraftSession(session) : undefined;
        if (!session) {
          setLocalStatus("degraded");
          return;
        }
        const local = createDraftCapture(session, setLocalStatus);
        capture.current = local;
        openedSessionId = session.sessionId;
        owners.current.opened(session.sessionId, local);
        if (pending.current !== null) {
          snapshot.current = local.change(pending.current, stamp.current.version);
          // The recaptured text is the export's truth: exportSceneText must
          // never fall back to the server body over unsaved words.
          latest.current = pending.current;
          void local.flush();
        } else setLocalStatus("protected");
      })().catch(() => {
        if (!retired) setLocalStatus("degraded");
      }).finally(() => clearTimeout(timeout));
      return () => {
        clearTimeout(timeout);
        retired = true;
        const previous = capture.current;
        capture.current = null;
        owners.current.current(null);
        if (previous) {
          const sessionId = openedSessionId;
          void previous.teardown().finally(() => {
            if (sessionId !== null) owners.current.retired(sessionId);
          });
        }
      };
    }
  }, [documentKey, policyTick, sceneId, novelId]);
  const id = useRef(sceneId);
  id.current = sceneId;
  const chapter = useRef(chapterId);
  chapter.current = chapterId;
  const novel = useRef(novelId);
  novel.current = novelId;
  // The tail of the write queue. Never rejects: `attempt` resolves every path.
  const writes = useRef<Promise<FlushOutcome>>(Promise.resolve("clean"));
  /** Write the pending body once, retaining newer text and ignoring retired answers. */
  const attempt = useCallback(async (): Promise<FlushOutcome> => {
    const body = pending.current;
    const target = id.current;
    // The attempt's own targets: a landed answer must invalidate the read
    // family of the scene it wrote, even when this document has since been
    // retired and the refs now name another scene/chapter/novel.
    const targetChapter = chapter.current;
    const targetNovel = novel.current;
    if (body === null || target === null) {
      // A clean flush consumes the pending overwrite too: nothing was
      // written, so the next real save must stay guarded.
      overwriteNext.current = false;
      return "clean";
    }
    const expected = overwriteNext.current ? null : stamp.current.version;
    overwriteNext.current = false;
    // The body stays in `pending` until the answer: dropping it here is what
    // made a refused write unrecoverable. A body edited while this request is
    // in flight replaces it there and must survive the answer.
    const attemptGeneration = generation.current;
    const sequence = edit.current;
    const sent = snapshot.current;
    const writer = capture.current;
    setStatus("saving");
    try {
      const { data, error, response } = await client.PUT("/api/writing/scenes/{scene_id}", {
        params: { path: { scene_id: target } },
        body:
          expected === null
            ? { body }
            : { body, expected_version: expected },
      });
      // A save that lands after the scene switched still reaches the
      // store: the retired writer is closed, and the closed-writer
      // acknowledgement retires exactly the landed generation. Its
      // conflicts stay the old document's — the new one never raises a
      // face for an answer it never asked for.
      const retired = attemptGeneration !== generation.current;
      if (retired && response.status === 409) return "stale";
      if (response.status === 409) {
        // Another tab moved the prose. The stamp stays the one this
        // document was written from: adopting the server's moved stamp
        // would let this stale body overwrite on the next keystroke.
        conflictRef.current = true;
        setConflict(true);
        setStatus("failed");
        return "failed";
      }
      // `error` is the parsed error body; a non-2xx with an empty body (a
      // proxy's 502, a bare 413) leaves it undefined while still not saving
      // anything. The status is the authority, not the body.
      if (error !== undefined || !response.ok) {
        if (retired) return "stale";
        setStatus("failed");
        return "failed";
      }
      // The landed answer's stamp is the truth the guard follows next —
      // content, so a title edit beside it never refuses a prose save.
      // The retired generation's answer only reaches the store: its
      // writer is closed by the switch, and the closed-writer
      // acknowledgement retires exactly the landed generation. The new
      // document owns stamp, conflict face and status.
      const landed = sequence === edit.current;
      const covered = sent ?? (landed ? snapshot.current : null);
      if (covered) acknowledgeLanded(owners.current, covered, writer ?? owners.current.owner(covered.sessionId));
      // A capture recaptured by a new session after disable/re-enable during
      // this PUT holds the same accepted text under its own session: it is
      // acknowledged too, never left behind as an orphan stored draft.
      const recaptured = landed ? snapshot.current : null;
      if (
        recaptured !== null &&
        recaptured !== covered &&
        recaptured.sessionId !== covered?.sessionId &&
        recaptured.text === body
      ) {
        acknowledgeLanded(owners.current, recaptured, owners.current.owner(recaptured.sessionId));
      }
      // A landed save has committed the body on the server regardless of
      // whether this attempt is still the document's. A retired attempt's
      // target chapter may be inactive: invalidation only marks it stale
      // and never refetches it, so a reopen would initialize the editor
      // from the old cached row (and the next save would 409 falsely).
      // Write the landed row into the target list first; the invalidation
      // beside it then refetches active queries (after the commit, so the
      // read is fresh), while an inactive cache already carries the truth.
      // The current document's scene/version keys are never touched by a
      // stale attempt.
      if (retired && targetChapter !== null && data !== undefined) {
        writeSceneRowInCache(targetChapter, data);
      }
      if (targetChapter !== null && targetNovel !== null) {
        invalidateSceneReads(targetChapter, targetNovel);
      }
      // A landed save re-resolves comment anchors server-side (2.4):
      // the decorations and panels must refetch, not keep the offsets
      // and is_live flags of the pre-save text (PR #1435 F1).
      invalidateSceneVersionReads(target);
      if (retired) return "stale";
      conflictRef.current = false;
      setConflict(false);
      if (data?.body_version) stamp.current.version = data.body_version;
      if (landed) {
        snapshot.current = null;
        pending.current = null;
        releasePendingLock(pendingLock);
        setStatus("saved");
      } else {
        // A newer body is waiting: this answer saved older words, and saying
        // „Gespeichert" over the newer, unsent ones would be the lie this hook
        // exists to remove. Its flush says so when it lands.
        setStatus("saving");
      }
      return "saved";
    } catch {
      if (attemptGeneration !== generation.current) return "stale";
      setStatus("failed");
      return "failed";
    }
  }, []);

  /** Serialize writes and settle the latest draft before allowing a caller to leave. */
  const flush = useCallback((): Promise<FlushOutcome> => {
    if (timer.current !== null) {
      clearTimeout(timer.current);
      timer.current = null;
    }
    const next = writes.current.then(async () => {
      let outcome = await attempt();
      // Typing can replace the body while its PUT is in flight. A leave must
      // wait for that replacement too, and stop if any write fails.
      while (outcome === "saved" && pending.current !== null) {
        outcome = await attempt();
      }
      return outcome;
    });
    writes.current = next;
    return next;
  }, [attempt]);

  /** Keep the latest body and restart its debounce without hiding a failed save. */
  const schedule = useCallback(
    (body: string) => {
      edit.current++;
      latest.current = body;
      pending.current = body;
      // A failure stays named while its body waits for the retry — a message
      // that vanishes on the next keystroke and returns 800 ms later is
      // flicker, not information. Only a flushed success clears it.
      setStatus((s) => (s === "failed" ? "failed" : "saving"));
      const local = capture.current;
      if (local) {
        snapshot.current = local.change(body, stamp.current.version);
      }
      const target = id.current;
      if (target !== null) acquirePendingLock(pendingLock, target);
      if (timer.current !== null) clearTimeout(timer.current);
      timer.current = window.setTimeout(() => void flush(), AUTOSAVE_DELAY_MS);
    },
    [flush],
  );

  /** The conflict face's one door: land the held body unconditionally,
   *  then let the answer's stamp guard the next save again. */
  const overwrite = useCallback((): Promise<FlushOutcome> => {
    overwriteNext.current = true;
    return flush();
  }, [flush]);

  /** Drop the unsaved draft: the user chose to leave it behind. */
  const discard = useCallback(() => {
    // Explicit user discard: the local generation is fenced too, so a delayed
    // capture write of the dropped text cannot resurrect it.
    const local = capture.current;
    const discarded = snapshot.current;
    if (local && discarded) void local.discard(discarded).then(ok => {
      if (!ok) discardUnlanded(owners.current, discarded, local);
    });
    latest.current = null;
    snapshot.current = null;
    pending.current = null;
    releasePendingLock(pendingLock);
    overwriteNext.current = false;
    generation.current += 1;
    if (timer.current !== null) {
      clearTimeout(timer.current);
      timer.current = null;
    }
    conflictRef.current = false;
    setConflict(false);
    setStatus("idle");
  }, []);

  // The retirement's other half (the render-phase block above may not
  // setState): once the key change commits, the old document's conflict
  // face and engaged status must not stand on the new document — an
  // in-flight answer retired as `stale` touches neither, and an undo
  // restoring a clean body would otherwise keep showing the conflict.
  // Trigger: only a documentKey change past the initial one (scene
  // switch, zen swap, undo restore — the same renders that retired the
  // draft). Mount (initial key already recorded) and ordinary saves
  // (key unchanged) never fire it, so a draft typed into the new
  // document right after the bump keeps its `saving` untouched.
  useEffect(() => {
    if (retiredKey.current === documentKey) return;
    retiredKey.current = documentKey;
    conflictRef.current = false;
    setConflict(false);
    setStatus("idle");
  }, [documentKey]);

  /** The live document's stamp, read at call time — never the cache row. */
  const documentVersion = useCallback((): string | null => stamp.current.version, []);

  // The chrome's faces read the one store: mirror every status into it, and
  // rest it at idle when the editor goes away (the shelf's Ruhe face). The
  // mirror is an effect, so an in-flight answer that lands after unmount —
  // a no-op setState — cannot repaint the chrome of a page that is gone.
  useEffect(() => {
    setSaveStatus(status);
  }, [status]);
  useEffect(() => () => setSaveStatus("idle"), []);

  // What stays here of the guards is the retry while the tab lives: a tab
  // hidden mid-debounce flushes now, because nothing may type it back to
  // life. The unload prompt and the in-app leave belong to the page.
  useEffect(() => {
    function onHidden() {
      if (document.visibilityState === "hidden") void flush();
    }
    document.addEventListener("visibilitychange", onHidden);
    return () => {
      document.removeEventListener("visibilitychange", onHidden);
      // Retire every answer still in flight first, then send the last body:
      // this flush's own attempt is captured after the bump, so it lands —
      // the earlier ones do not. Once that final flush settles without
      // clearing `pending` (a failed or offline save on an unmounting
      // editor), release the pending-edit lock: the editor that held it is
      // gone, while a policy re-run of the capture effect keeps the hold.
      generation.current += 1;
      void flush().finally(() => {
        if (pending.current !== null) releasePendingLock(pendingLock);
      });
    };
  }, [flush]);

  return {
    status,
    localStatus,
    currentText: () => latest.current,
    unsaved: unsavedStatus(status),
    conflict,
    schedule,
    flush,
    overwrite,
    discard,
    documentVersion,
    documentConflict: () => conflictRef.current,
  };
}
