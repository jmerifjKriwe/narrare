/* eslint-disable */
// The recovery reader — a standalone page at the fixed address /recovery/.
// It boots without any server contact: no API read, no health check, no
// router. The drafts database the editor wrote (same browser profile, same
// origin) is read directly; manuscript text is untrusted content and is
// rendered only as text (textContent / pre), never as markup. Export hands
// out the exact UTF-8 bytes and consumes nothing. The store contract is not
// copied: the reader bundles the writing capability's own draftStore, so a
// group discard, the apply's consumption and the protection switch run the
// very transactions the editor runs (reviewed Task 1 contract). Identical
// text for the same scene collapses into one card — session identities are
// kept, so one discard names them all.
import {
  discardDraftGroup,
  listDrafts,
  readDraftPolicy,
  setDraftProtection,
} from "../draftStore";

function announcePolicyChange() {
  try { localStorage.setItem("writing-policy", String(Date.now())); } catch {}
}

// The catalogs are inlined at build time from the writing capability's
// sorted catalogs (recoveryBuild in web/vite.config.ts); the stored
// language key is what recoveryPrepare writes for this profile. The
// source locale's keys back every missing translation.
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

function show(text, tone) {
  note.textContent = text;
  note.dataset.tone = tone || "warning";
  note.hidden = false;
}

function el(name, className, text) {
  const node = document.createElement(name);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function when(capturedAt) {
  try {
    return new Intl.DateTimeFormat(LANG, { dateStyle: "medium", timeStyle: "short" })
      .format(new Date(capturedAt));
  } catch {
    return new Date(capturedAt).toISOString();
  }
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

function exportText(name, text) {
  const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = name;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 500);
}

/** The store's own group contract runs the removal — all checks before any
 *  delete, in one transaction, live writer bindings kept. The reader only
 *  names the outcome. Returns to the caller for the discard/apply doors. */
async function removeGroup(rows) {
  return discardDraftGroup(rows);
}

/** After a card left, focus moves to the next card's text — or, when the
 *  list is empty, to the heading. A keyboard discard never strands focus
 *  on the removed button. */
function focusAfterRemoval() {
  const next = list.querySelectorAll(".draft")[0];
  const target = next ? next.querySelector("pre") : heading;
  if (target) target.focus();
}

/** The store's truth for a refused selection: a group discard that finds
 *  every selected row already gone is not a failed cleanup — the removal
 *  already happened. All checks precede any delete, so a refusal over an
 *  empty selection names exactly that. */
async function selectionAlreadyGone(rows) {
  const ids = new Set(rows.map((row) => row.sessionId));
  const drafts = await listDrafts();
  return !drafts.some((draft) => ids.has(draft.sessionId));
}

function nameOf(row) {
  return {
    book: row.bookTitle || row.bookId,
    scene: row.sceneTitle || row.sceneId,
  };
}

function card(row, group) {
  const article = el("article", "draft");
  const names = nameOf(row);
  const meta = el("p", "draft__meta");
  const bookName = el("span", "draft__book", names.book);
  const sceneName = el("span", "draft__scene", names.scene);
  const stamp = el("span", "draft__when", when(row.capturedAt));
  meta.append(
    bookName,
    sceneName,
    stamp,
    el("span", "draft__seq", "#" + row.sequence),
  );
  const pre = el("pre", "draft__text", row.text);
  pre.tabIndex = 0;
  pre.setAttribute("aria-label", COPY.read);
  const actions = el("div", "draft__actions");
  const readButton = el("button", undefined, COPY.read);
  readButton.type = "button";
  readButton.addEventListener("click", () => pre.focus());
  const exportButton = el("button", undefined, COPY.export);
  exportButton.type = "button";
  exportButton.addEventListener("click", () => exportText(COPY.storedFilename + "-" + row.sceneId + ".txt", row.text));
  actions.append(readButton, exportButton);
  if (group.rows.length > 1) {
    meta.append(el("span", "draft__sessions", COPY.groupNote + " (" + group.rows.length + ")"));
  }
  const discardButton = el("button", undefined, group.rows.length > 1 ? COPY.discardGroup : COPY.discard);
  discardButton.type = "button";
  discardButton.className = "draft__discard";
  discardButton.addEventListener("click", async () => {
    discardButton.disabled = true;
    try {
      // The store refuses a drifted or partly-removed selection with
      // false — every check precedes any delete, so the store's truth is
      // untouched and the cards re-render from it. A refusal because a
      // selected row is already gone is not a failed discard: the
      // removal already happened, and the note names that.
      if (await removeGroup(group.rows) === false) {
        const gone = await selectionAlreadyGone(group.rows);
        show(gone ? COPY.alreadyRemoved : COPY.discardFailed, gone ? "warning" : "error");
        render(await listDrafts());
        focusAfterRemoval();
        return;
      }
      group.rows.forEach((item) => group.items.get(item.sessionId)?.remove());
      group.items.clear();
      if (!list.querySelector(".draft")) render([]);
      focusAfterRemoval();
    } catch {
      show(COPY.discardFailed, "error");
    } finally {
      discardButton.disabled = false;
    }
  });
  actions.append(discardButton);
  const compareButton = el("button", undefined, COPY.compare);
  compareButton.type = "button";
  compareButton.addEventListener("click", () => compare(group, row));
  actions.append(compareButton);
  const diff = el("div", "draft__diff", "");
  diff.hidden = true;
  article.append(meta, pre, actions, diff);
  return article;
}

/** The compare's one read: the scene as the server holds it right now.
 *  A deleted scene or book is named only on the observed 404s — a refusal
 *  or an outage names the comparison impossible, never a maybe — and the
 *  card takes the names the server holds now. */
async function compare(group, row) {
  show(COPY.offlineNote, "warning");
  let server = null;
  try {
    const response = await fetch("/api/writing/scenes/" + encodeURIComponent(row.sceneId), { headers: { accept: "application/json" } });
    if (response.ok) {
      const data = await response.json();
      server = { body: String(data.body ?? ""), version: data.body_version ?? null, title: data.title ?? null };
    } else if (response.status === 404) {
      let book = null;
      try {
        book = await fetch("/api/writing/novels/" + encodeURIComponent(row.bookId), { headers: { accept: "application/json" } });
      } catch {
        book = null;
      }
      if (book && book.status === 404) {
        show(COPY.bookDeleted, "error");
        return;
      }
      if (book && book.ok) {
        show(COPY.sceneDeleted, "warning");
        return;
      }
      // A refusal or an outage during the book check: the comparison is
      // impossible — the draft is never treated as orphaned on a maybe.
      show(navigator.onLine ? COPY.compareFailed : COPY.offlineNote, "error");
      return;
    } else {
      server = null;
    }
  } catch {
    server = null;
  }
  if (server === null) {
    show(navigator.onLine ? COPY.compareFailed : COPY.offlineNote, "error");
    return;
  }
  const diff = group.card?.querySelector(".draft__diff");
  if (!diff) return;
  diff.replaceChildren();
  diff.hidden = false;
  const before = el("div", "draft__side", "");
  before.append(el("p", "draft__sideTitle", COPY.currentVersion));
  const serverPre = el("pre", "draft__text", server.body);
  serverPre.tabIndex = 0;
  before.append(serverPre);
  const after = el("div", "draft__side", "");
  after.append(el("p", "draft__sideTitle", COPY.draftVersion));
  const draftPre = el("pre", "draft__text", row.text);
  draftPre.tabIndex = 0;
  after.append(draftPre);
  diff.append(before, after);
  // The card names what the server holds now, when it said so.
  if (server.title) {
    const sceneName = group.card?.querySelector(".draft__scene");
    if (sceneName) sceneName.textContent = server.title;
  }
  if (server.body === row.text) {
    show(COPY.sameText, "warning");
    return;
  }
  show(COPY.conflictNewer, "warning");
  const applyButton = el("button", undefined, COPY.apply);
  applyButton.type = "button";
  applyButton.className = "draft__apply";
  applyButton.addEventListener("click", async () => {
    applyButton.disabled = true;
    // The stored sequence is re-read just before the write: an editor that
    // came back between compare and apply must not be overwritten silently.
    let stale = false;
    try {
      const selection = await withDatabase((db) =>
        readSelection(db, group.rows.map((item) => item.sessionId)));
      stale = group.rows.some((item) => {
        const stored = selection.drafts[item.sessionId];
        const writer = selection.writers[item.sessionId];
        return (
          !stored ||
          stored.sequence !== item.sequence ||
          stored.text !== item.text ||
          !writer ||
          writer.watermark !== item.sequence
        );
      });
    } catch {
      stale = true;
    }
    if (stale) {
      show(COPY.drift, "error");
      applyButton.disabled = false;
      return;
    }
    let landed = false;
    try {
      const response = await fetch("/api/writing/scenes/" + encodeURIComponent(row.sceneId), {
        method: "PUT",
        headers: { "content-type": "application/json", accept: "application/json" },
        body: JSON.stringify(
          server.version === null || server.version === undefined
            ? { body: row.text, preserve_replaced: true }
            : { body: row.text, expected_version: server.version, preserve_replaced: true },
        ),
      });
      landed = response.ok;
    } catch {
      landed = false;
    }
    if (!landed) {
      show(COPY.applyFailed, "error");
      applyButton.disabled = false;
      return;
    }
    try {
      if (await removeGroup(group.rows) === false) {
        // The server holds the applied text; the local copy could not be
        // retired. Refresh the cards from the store's truth — the group
        // re-renders for a fresh selection, the copy stays reviewable.
        // The retry door is the refreshed card's own discard, and the
        // store's group contract refuses any newer draft (sequence drift)
        // before it deletes — a retry cannot remove newer text. A refusal
        // because a selected row is already gone is no failed cleanup:
        // the removal already happened, and the note names that.
        if (await selectionAlreadyGone(group.rows)) {
          show(COPY.alreadyRemoved, "warning");
        } else {
          show(COPY.cleanupFailed, "error");
        }
        render(await listDrafts());
        focusAfterRemoval();
        return;
      }
      group.rows.forEach((item) => group.items.get(item.sessionId)?.remove());
      group.items.clear();
      if (!list.querySelector(".draft")) render([]);
      focusAfterRemoval();
    } catch {
      show(COPY.cleanupFailed, "error");
      // The refresh itself must not escape the handler: a store that
      // throws again leaves the note standing over the cards as they are.
      try {
        render(await listDrafts());
      } catch {}
      focusAfterRemoval();
    }
  });
  diff.append(applyButton);
}

/** Identical text for the same scene collapses into one card; every
 *  collapsed session identity is kept in the group so one discard can name
 *  them all. The card's timestamp is the latest capture in the group. */
function groupDrafts(drafts) {
  const groups = new Map();
  for (const draft of drafts) {
    const key = draft.bookId + ":" + draft.sceneId + ":" + draft.text;
    const group = groups.get(key) || { key, rows: [], items: new Map(), card: null };
    group.rows.push(draft);
    groups.set(key, group);
  }
  const list = [...groups.values()];
  for (const group of list) group.rows.sort((a, b) => (b.capturedAt || 0) - (a.capturedAt || 0));
  return list.sort((a, b) => (b.rows[0].capturedAt || 0) - (a.rows[0].capturedAt || 0));
}

function render(drafts) {
  list.replaceChildren();
  if (!drafts.length) {
    list.append(el("p", "reader__intro", COPY.readerEmpty));
    return;
  }
  for (const group of groupDrafts(drafts)) {
    const article = card(group.rows[0], group);
    group.card = article;
    // One card per group; every session identity maps to it so a landed
    // apply or a group discard removes the card it named.
    for (const row of group.rows) group.items.set(row.sessionId, article);
    list.append(article);
  }
}

function isUnprepared() {
  return !window.isSecureContext || !("serviceWorker" in navigator);
}

/** The writing-owned protection switch: switching it off explains what
 *  removal means, requires the confirmation, and purges this profile's
 *  copies through the store's own confirmed disable. */
function protectionSwitch(enabled) {
  const label = el("label", "reader__switch");
  const input = document.createElement("input");
  input.type = "checkbox";
  input.setAttribute("role", "switch");
  input.setAttribute("aria-checked", String(enabled));
  input.checked = enabled;
  const text = el("span", undefined, COPY.policy);
  label.append(input, text);
  const dialog = el("div", "reader__confirm");
  dialog.setAttribute("role", "alertdialog");
  dialog.setAttribute("aria-modal", "true");
  dialog.setAttribute("aria-labelledby", "reader-confirm-title");
  dialog.hidden = true;
  const title = el("h2", "reader__confirmTitle", COPY.disable);
  title.id = "reader-confirm-title";
  const body = el("p", "reader__confirmBody", COPY.sharedDevice);
  const cancel = el("button", "reader__cancel", COPY.keep);
  cancel.type = "button";
  const confirm = el("button", "reader__confirmBtn", COPY.confirmDisable);
  confirm.type = "button";
  dialog.append(title, body, cancel, confirm);
  const sync = () => input.setAttribute("aria-checked", String(input.checked));
  input.addEventListener("change", async () => {
    if (!input.checked) {
      dialog.hidden = false;
      main.inert = true;
      cancel.focus();
      return;
    }
    // Switching on is the switch's own door: a fresh policy epoch, then
    // every open editor follows the storage key and re-opens its capture.
    input.disabled = true;
    try {
      await setDraftProtection(true);
      announcePolicyChange();
    } catch {
      input.checked = false;
      show(COPY.storageBlocked, "error");
    } finally {
      input.disabled = false;
      sync();
    }
  });
  function closeDialog() {
    dialog.hidden = true;
    main.inert = false;
    input.checked = true;
    sync();
    input.focus();
  }
  cancel.addEventListener("click", closeDialog);
  dialog.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      event.stopPropagation();
      closeDialog();
      return;
    }
    if (event.key !== "Tab") return;
    // The dialog owns the keyboard: Tab cycles its two doors, the page
    // behind stays inert until the question is answered.
    const doors = [cancel, confirm];
    const at = doors.indexOf(document.activeElement);
    event.preventDefault();
    doors[(at + (event.shiftKey ? doors.length - 1 : 1)) % doors.length].focus();
  });
  confirm.addEventListener("click", async () => {
    confirm.disabled = true;
    try {
      await setDraftProtection(false);
      announcePolicyChange();
      main.inert = false;
      dialog.hidden = true;
      input.checked = false;
      render([]);
      focusAfterRemoval();
    } catch {
      show(COPY.purgeFailed, "error");
      input.checked = true;
    } finally {
      confirm.disabled = false;
    }
  });
  return { label, dialog };
}

async function readPolicy() {
  try {
    return await readDraftPolicy();
  } catch {
    return null;
  }
}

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
    show(isUnprepared() ? COPY.limit : COPY.storageBlocked, isUnprepared() ? "warning" : "error");
    return;
  }
  if (isUnprepared()) {
    // The honest limit: nothing here pretends to prepare. The copies stay
    // readable and exportable — all this context can offer.
    show(COPY.limit, "warning");
  } else if (navigator.onLine === false) {
    show(COPY.offlineNote, "warning");
  }
  // The switch mounts only when the store is here to answer — never on a
  // fresh profile, whose database must stay uncreated by the reader.
  const policy = await readPolicy();
  if (policy) {
    const mounted = protectionSwitch(policy.enabled);
    document.querySelector("main.reader").append(mounted.label);
    document.body.append(mounted.dialog);
  }
  render(drafts);
  document.documentElement.dataset.controlled = navigator.serviceWorker?.controller ? "true" : "false";
  // One ready message, after boot ran, and only under the worker's
  // control — an uncontrolled document has no generation to prove.
  if (navigator.serviceWorker?.controller) {
    window.parent.postMessage("reader-ready", window.location.origin);
  }
}

void boot();
