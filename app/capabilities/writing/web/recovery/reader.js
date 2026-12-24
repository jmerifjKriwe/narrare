/* eslint-disable */
// The recovery reader — a standalone page at the fixed address /recovery/.
// This file is the boot entry the recovery build bundles (and the only
// thing it bundles: the page behaviour lives in the testable core beside
// it, readerCore.js). It boots without any server contact: no API read, no
// health check, no router. The catalogs are inlined at build time from the
// writing capability's sorted catalogs (recoveryBuild in web/vite.config.ts);
// the stored language key is what recoveryPrepare writes for this profile.
// The source locale's keys back every missing translation.
import { createReaderPage } from "./readerCore";
import {
  discardDraftGroup,
  listDrafts,
  readDraftPolicy,
  setDraftProtection,
} from "../draftStore";

const LANG = (() => {
  try { return localStorage.getItem("writing-reader-language") || READER_SOURCE; } catch { return READER_SOURCE; }
})();
const COPY = { ...READER_CATALOGS[READER_SOURCE], ...(READER_CATALOGS[LANG] ?? {}) };
document.documentElement.lang = LANG;

const note = document.querySelector("#reader-note");
const list = document.querySelector("#reader-list");
const heading = document.querySelector("#reader-heading");
const intro = document.querySelector("#reader-intro");
const main = document.querySelector("main.reader");

function announcePolicyChange() {
  try { localStorage.setItem("writing-policy", String(Date.now())); } catch {}
}

function isUnprepared() {
  return !window.isSecureContext || !("serviceWorker" in navigator);
}

/** One open of the drafts store. The reader never writes a snapshot; the
 *  writes it can ask for run through the bundled store's own contract. */
async function withDatabase(operation) {
  const db = await new Promise((resolve, reject) => {
    // Versionless: the EDITOR owns the schema. A database that does not
    // exist yet must stay uncreated — aborting this upgrade leaves nothing
    // behind, so the editor's first open still builds the real stores.
    const request = indexedDB.open("narrare-writing-drafts");
    request.onupgradeneeded = () => request.transaction?.abort();
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  try {
    return await operation(db);
  } catch (error) {
    if (error && error.name === "NotFoundError") return [];
    throw error;
  } finally {
    db.close();
  }
}

/** The guarded apply re-reads the selection in ONE transaction: the stored
 *  rows and the writers as they are right now — a discard in another
 *  reader makes a stale card refuse before anything is written. */
function readSelection(db, sessionIds) {
  return new Promise((resolve, reject) => {
    const tx = db.transaction(["drafts", "writers"], "readonly");
    const drafts = {};
    const writers = {};
    for (const id of sessionIds) {
      const d = tx.objectStore("drafts").get(id);
      const w = tx.objectStore("writers").get(id);
      d.onsuccess = () => { drafts[id] = d.result; };
      w.onsuccess = () => { writers[id] = w.result; };
    }
    tx.oncomplete = () => resolve({ drafts, writers });
    tx.onerror = () => reject(tx.error);
  });
}

async function readPolicy() {
  try {
    return await readDraftPolicy();
  } catch {
    return null;
  }
}

/** Whether a live editor holds a pending unsaved edit for the scene. The
 *  editor holds the Web Lock "narrare-writing-pending:<sceneId>" while the
 *  draft waits in its debounce, on the wire or failed in memory; a closed
 *  tab's lock is released by the browser. An environment without the Locks
 *  API (or a failed query) cannot establish the absence, so the apply
 *  refuses. */
async function readPendingEdit(sceneId) {
  try {
    if (!navigator.locks || typeof navigator.locks.query !== "function") return true;
    const state = await navigator.locks.query();
    return (state.held || []).some(lock => lock.name === "narrare-writing-pending:" + sceneId);
  } catch {
    return true;
  }
}

/** The channel every open reader of this profile shares: a confirmed
 *  profile purge announced by one reaches the others, which re-read the
 *  store's truth and drop the purged text from their cards. */
const purgeChannel = typeof BroadcastChannel !== "undefined"
  ? new BroadcastChannel("narrare-writing-recovery")
  : null;

const page = createReaderPage({
  copy: COPY,
  lang: LANG,
  note,
  list,
  heading,
  main,
  store: { listDrafts, discardDraftGroup, setDraftProtection },
  io: {
    readSelection: (sessionIds) => withDatabase((db) => readSelection(db, sessionIds)),
    readPendingEdit,
    announcePurge: () => {
      if (purgeChannel) purgeChannel.postMessage({ type: "profile-purge" });
    },
    onPurge: (handle) => {
      if (!purgeChannel) return () => {};
      const receive = (event) => {
        if (event.data && event.data.type === "profile-purge") handle();
      };
      purgeChannel.addEventListener("message", receive);
      return () => purgeChannel.removeEventListener("message", receive);
    },
  },
  announcePolicyChange,
});

async function boot() {
  document.title = COPY.readerTitle ?? document.title;
  heading.textContent = COPY.readerTitle ?? heading.textContent;
  heading.tabIndex = -1;
  intro.textContent = COPY.readerIntro ?? intro.textContent;
  let drafts = [];
  try {
    drafts = await listDrafts();
  } catch {
    // Two honest names for a refused read: on an address where no worker
    // can ever prepare, the limit is the context itself; on a secure
    // origin the storage is what failed.
    page.show(isUnprepared() ? COPY.limit : COPY.storageBlocked, isUnprepared() ? "warning" : "error");
    return;
  }
  if (isUnprepared()) {
    // The honest limit: nothing here pretends to prepare. The copies stay
    // readable and exportable — all this context can offer.
    page.show(COPY.limit, "warning");
  } else if (navigator.onLine === false) {
    page.show(COPY.offlineNote, "warning");
  }
  // The switch mounts only when the store is here to answer — never on a
  // fresh profile, whose database must stay uncreated by the reader.
  const policy = await readPolicy();
  if (policy) {
    const mounted = page.protectionSwitch(policy.enabled);
    document.querySelector("main.reader").append(mounted.label);
    document.body.append(mounted.dialog);
  }
  page.render(drafts);
  document.documentElement.dataset.controlled = navigator.serviceWorker?.controller ? "true" : "false";
  // One ready message, after boot ran, and only under the worker's
  // control — an uncontrolled document has no generation to prove.
  if (navigator.serviceWorker?.controller) {
    window.parent.postMessage("reader-ready", window.location.origin);
  }
}

void boot();
