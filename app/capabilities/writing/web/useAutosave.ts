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
  if (stamp.current.key !== documentKey) {
    stamp.current = { key: documentKey, version: bodyVersion };
    // Retire the old document's draft with its stamp: a body typed into
    // the pre-accept (or pre-undo) document must never be written under
    // the stamp the re-initialized document just adopted — the CAS would
    // pass and the typed body would silently overwrite what the accept
    // or undo landed. The new document starts with nothing pending;
    // in-flight answers belong to the retired generation.
    pending.current = null;
    overwriteNext.current = false;
    generation.current += 1;
    if (timer.current !== null) {
      clearTimeout(timer.current);
      timer.current = null;
    }
  }
  const capture = useRef<DraftCapture | null>(null);
  // The session's capture, kept beyond the document's retirement: cleanup
  // retries must run through the OWNING capture so its failure set is
  // resolved on success.
  const captureLog = useRef<Map<string, DraftCapture>>(new Map());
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
        captureLog.current.set(session.sessionId, local);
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
        if (previous) void previous.teardown();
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
      const covered = sent ?? (sequence === edit.current ? snapshot.current : null);
      const local = writer ?? capture.current;
      if (covered && local) {
        void local.acknowledge(covered).then(ok => {
          if (ok) return;
          // The retry runs through the OWNING capture so its failure set
          // is resolved on success — a direct store retry would succeed
          // while the editor stayed degraded forever.
          queueCleanup(() => {
            const owner = captureLog.current.get(covered.sessionId);
            return owner ? owner.acknowledge(covered) : acknowledgeDraft(covered);
          });
        });
      }
      if (retired) return "stale";
      conflictRef.current = false;
      setConflict(false);
      if (data?.body_version) stamp.current.version = data.body_version;
      if (sequence === edit.current) {
        snapshot.current = null;
        pending.current = null;
        setStatus("saved");
      } else {
        // A newer body is waiting: this answer saved older words, and saying
        // „Gespeichert" over the newer, unsent ones would be the lie this hook
        // exists to remove. Its flush says so when it lands.
        setStatus("saving");
      }
      if (chapter.current !== null && novel.current !== null) {
        invalidateSceneReads(chapter.current, novel.current);
      }
      // A landed save re-resolves comment anchors server-side (2.4):
      // the decorations and panels must refetch, not keep the offsets
      // and is_live flags of the pre-save text (PR #1435 F1).
      if (target !== null) {
        invalidateSceneVersionReads(target);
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
      if (!ok) {
        queueCleanup(async () => {
          // The owner first — its failure set clears on success — but a
          // torn-down capture declines every discard forever: teardown
          // follows discard on the leave path, so the store answers the
          // retry instead. The dropped draft must not survive in storage.
          const owner = captureLog.current.get(discarded.sessionId);
          return (owner ? await owner.discard(discarded) : false) || discardDraft(discarded);
        });
      }
    });
    latest.current = null;
    snapshot.current = null;
    pending.current = null;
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
      // the earlier ones do not.
      generation.current += 1;
      void flush();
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
