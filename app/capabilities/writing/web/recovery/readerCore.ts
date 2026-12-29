/* eslint-disable */
// The recovery reader's testable core. reader.js — the file the recovery
// build bundles — stays the boot entry: it resolves the build-time catalogs
// and the page's elements, then hands them here together with the store's
// own operations and the guarded selection read. Nothing in this module
// runs at import time. The page contract is unchanged: manuscript text is
// untrusted content and is rendered only as text (textContent / pre), never
// as markup. Export hands out the exact UTF-8 bytes and consumes nothing.
// The store contract is not copied: the injected store is the writing
// capability's own draftStore, so a group discard, the apply's consumption
// and the protection switch run the very transactions the editor runs.
// Identical text for the same scene collapses into one card — session
// identities are kept, so one discard names them all.
//
// Every page function lives at module level and takes the injected deps as
// its first parameter: no behaviour hides in a closure, and each function
// stays small enough to read on its own (the decomposition is the reader's
// own structure, not a copy of it).

/** The card's row: the snapshot fields the reader renders and decides on. */
export type RecoveryRow = {
  bookId: string;
  sceneId: string;
  sessionId: string;
  bookTitle?: string | undefined;
  sceneTitle?: string | undefined;
  sequence: number;
  capturedAt: number;
  text: string;
};

/** One collapsed group of identical texts, with every session identity
 *  mapped to the card that names them. */
export type RecoveryGroup = {
  key: string;
  rows: RecoveryRow[];
  items: Map<string, HTMLElement>;
  card: HTMLElement | null;
};

/** The writing capability's own draft store — the operations the reader
 *  asks for, injected by the boot entry so the core stays testable. */
export type ReaderStore = {
  listDrafts: () => Promise<RecoveryRow[]>;
  discardDraftGroup: (rows: readonly RecoveryRow[]) => Promise<boolean>;
  setDraftProtection: (enabled: boolean) => Promise<void>;
};

/** The guarded selection re-read the apply runs through, injected by the
 *  boot entry: stored rows and writers as they are right now. */
export type ReaderIo = {
  readSelection: (sessionIds: readonly string[]) => Promise<{
    drafts: Record<string, RecoveryRow | undefined>;
    writers: Record<string, { watermark: number } | undefined>;
  }>;
  /** True when a live editor holds a pending unsaved edit for the scene, or
   *  when that cannot be established — the apply then refuses to write. */
  readPendingEdit: (sceneId: string) => Promise<boolean>;
  /** Announce this reader's confirmed profile purge to the other open
   *  readers of the same profile (optional: a test without a channel). */
  announcePurge?: () => void;
  /** Hear another open reader's confirmed profile purge; returns the
   *  unsubscribe. */
  onPurge?: (handle: () => void) => () => void;
};

export type ReaderPage = {
  show: (text: string, tone?: string) => void;
  card: (row: RecoveryRow, group: RecoveryGroup) => HTMLElement;
  render: (drafts: RecoveryRow[]) => void;
  compare: (group: RecoveryGroup, row: RecoveryRow) => Promise<void>;
  protectionSwitch: (enabled: boolean) => { label: HTMLElement; dialog: HTMLElement };
  focusAfterRemoval: () => void;
  selectionAlreadyGone: (rows: readonly RecoveryRow[]) => Promise<boolean>;
};

/** Everything the page needs from its boot entry: the copy, the page's
 *  elements, the store's own operations and the guarded read. */
type ReaderDeps = {
  copy: Record<string, string>;
  lang: string;
  note: HTMLElement;
  list: HTMLElement;
  heading: HTMLElement;
  main: HTMLElement;
  store: ReaderStore;
  io: ReaderIo;
  announcePolicyChange: () => void;
};

/** The capture time in the reader's language; a formatter the platform
 *  cannot build falls back to the timestamp's own ISO form. */
export function formatWhen(capturedAt: number, lang: string): string {
  try {
    return new Intl.DateTimeFormat(lang, { dateStyle: "medium", timeStyle: "short" })
      .format(new Date(capturedAt));
  } catch {
    return new Date(capturedAt).toISOString();
  }
}

export function nameOf(row: RecoveryRow): { book: string; scene: string } {
  return {
    book: row.bookTitle || row.bookId,
    scene: row.sceneTitle || row.sceneId,
  };
}

/** Identical text for the same scene collapses into one card; every
 *  collapsed session identity is kept in the group so one discard can name
 *  them all. The card's timestamp is the latest capture in the group. */
export function groupDrafts(drafts: RecoveryRow[]): RecoveryGroup[] {
  const groups = new Map<string, RecoveryGroup>();
  for (const draft of drafts) {
    const key = `${draft.bookId}:${draft.sceneId}:${draft.text}`;
    const group: RecoveryGroup = groups.get(key) ?? { key, rows: [], items: new Map(), card: null };
    group.rows.push(draft);
    groups.set(key, group);
  }
  const list = [...groups.values()];
  for (const group of list) group.rows.sort((a, b) => (b.capturedAt || 0) - (a.capturedAt || 0));
  // Every group holds at least the row that created it.
  return list.sort((a, b) => (b.rows[0]?.capturedAt || 0) - (a.rows[0]?.capturedAt || 0));
}

function exportText(name: string, text: string): void {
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

function el<K extends keyof HTMLElementTagNameMap>(
  name: K,
  className?: string,
  text?: string,
): HTMLElementTagNameMap[K] {
  const node = document.createElement(name);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

/** The copy is the build-time catalog: every key the core names is in it.
 *  One typed read stands in for the non-null assertion at each use — the
 *  value handed on is the catalog's own, unchanged. */
function say(deps: ReaderDeps, key: string): string {
  return deps.copy[key] as string;
}

function show(deps: ReaderDeps, text: string, tone?: string): void {
  deps.note.textContent = text;
  deps.note.dataset.tone = tone || "warning";
  deps.note.hidden = false;
}

/** After a card left, focus moves to the next card's text — or, when the
 *  list is empty, to the heading. A keyboard discard never strands focus
 *  on the removed button. */
function focusAfterRemoval(deps: ReaderDeps): void {
  const next = deps.list.querySelectorAll(".draft")[0];
  const target = next ? next.querySelector("pre") : deps.heading;
  if (target) target.focus();
}

/** The store's own group contract runs the removal — all checks before
 *  any delete, in one transaction, live writer bindings kept. The reader
 *  only names the outcome. */
function removeGroup(deps: ReaderDeps, rows: readonly RecoveryRow[]): Promise<boolean> {
  return deps.store.discardDraftGroup(rows);
}

/** The store's truth for a refused selection: a group discard that finds
 *  every selected row already gone is not a failed cleanup — the removal
 *  already happened. All checks precede any delete, so a refusal over an
 *  empty selection names exactly that. */
async function selectionAlreadyGone(deps: ReaderDeps, rows: readonly RecoveryRow[]): Promise<boolean> {
  const ids = new Set(rows.map((row) => row.sessionId));
  const drafts = await deps.store.listDrafts();
  return !drafts.some((draft) => ids.has(draft.sessionId));
}

function removeCards(group: RecoveryGroup): void {
  for (const item of group.rows) group.items.get(item.sessionId)?.remove();
  group.items.clear();
}

function render(deps: ReaderDeps, drafts: RecoveryRow[]): void {
  deps.list.replaceChildren();
  if (!drafts.length) {
    deps.list.append(el("p", "reader__intro", deps.copy.readerEmpty));
    return;
  }
  for (const group of groupDrafts(drafts)) {
    const [lead] = group.rows;
    if (lead === undefined) continue;
    const article = card(deps, lead, group);
    group.card = article;
    // One card per group; every session identity maps to it so a landed
    // apply or a group discard removes the card it named.
    for (const row of group.rows) group.items.set(row.sessionId, article);
    deps.list.append(article);
  }
}

function cardMeta(deps: ReaderDeps, row: RecoveryRow, group: RecoveryGroup): HTMLElement {
  const names = nameOf(row);
  const meta = el("p", "draft__meta");
  meta.append(
    el("span", "draft__book", names.book),
    el("span", "draft__scene", names.scene),
    el("span", "draft__when", formatWhen(row.capturedAt, deps.lang)),
    el("span", "draft__seq", `#${row.sequence}`),
  );
  if (group.rows.length > 1) {
    meta.append(el("span", "draft__sessions", `${deps.copy.groupNote} (${group.rows.length})`));
  }
  return meta;
}

/** The manuscript text: focusable, labelled for the read door, and always
 *  rendered as text. */
function draftText(readLabel: string | undefined, text: string): HTMLPreElement {
  const pre = el("pre", "draft__text", text);
  pre.tabIndex = 0;
  if (readLabel !== undefined) pre.setAttribute("aria-label", readLabel);
  return pre;
}

function readButton(label: string | undefined, pre: HTMLElement): HTMLButtonElement {
  const button = el("button", undefined, label);
  button.type = "button";
  button.addEventListener("click", () => pre.focus());
  return button;
}

function exportButton(deps: ReaderDeps, row: RecoveryRow): HTMLButtonElement {
  const button = el("button", undefined, deps.copy.export);
  button.type = "button";
  button.addEventListener("click", () => exportText(`${deps.copy.storedFilename}-${row.sceneId}.txt`, row.text));
  return button;
}

function discardButton(deps: ReaderDeps, group: RecoveryGroup): HTMLButtonElement {
  const button = el("button", undefined, group.rows.length > 1 ? deps.copy.discardGroup : deps.copy.discard);
  button.type = "button";
  button.className = "draft__discard";
  button.addEventListener("click", () => discardCard(deps, group, button));
  return button;
}

async function discardCard(deps: ReaderDeps, group: RecoveryGroup, button: HTMLButtonElement): Promise<void> {
  button.disabled = true;
  try {
    // The store refuses a drifted or partly-removed selection with false —
    // every check precedes any delete, so the store's truth is untouched
    // and the cards re-render from it. A refusal because a selected row is
    // already gone is not a failed discard: the removal already happened.
    if (await removeGroup(deps, group.rows) === false) {
      const gone = await selectionAlreadyGone(deps, group.rows);
      show(deps, gone ? say(deps, "alreadyRemoved") : say(deps, "discardFailed"), gone ? "warning" : "error");
      render(deps, await deps.store.listDrafts());
      focusAfterRemoval(deps);
      return;
    }
    removeCards(group);
    if (!deps.list.querySelector(".draft")) render(deps, []);
    focusAfterRemoval(deps);
  } catch {
    show(deps, say(deps, "discardFailed"), "error");
  } finally {
    button.disabled = false;
  }
}

function compareButton(deps: ReaderDeps, group: RecoveryGroup, row: RecoveryRow): HTMLButtonElement {
  const button = el("button", undefined, deps.copy.compare);
  button.type = "button";
  button.addEventListener("click", () => compare(deps, group, row));
  return button;
}

function card(deps: ReaderDeps, row: RecoveryRow, group: RecoveryGroup): HTMLElement {
  const article = el("article", "draft");
  const pre = draftText(deps.copy.read, row.text);
  const actions = el("div", "draft__actions");
  actions.append(
    readButton(deps.copy.read, pre),
    exportButton(deps, row),
    discardButton(deps, group),
    compareButton(deps, group, row),
  );
  const diff = el("div", "draft__diff", "");
  diff.hidden = true;
  article.append(cardMeta(deps, row, group), pre, actions, diff);
  return article;
}

type ServerScene = {
  body: string;
  version: string | null;
  title: string | null;
  chapterId: string | null;
};

/** What the compare learned: the server's scene, or the reason it has none. */
type SceneRead =
  | { kind: "scene"; server: ServerScene }
  | { kind: "book-deleted" }
  | { kind: "scene-deleted" }
  | { kind: "failed" };

/** The current book of the scene's chapter: the novel id the server holds
 *  now, or the reason there is none. */
type ChapterRead =
  | { kind: "novel"; novelId: string }
  | { kind: "book-deleted" }
  | { kind: "failed" };

/** The current book's name as the server holds it now, or the reason there
 *  is none. */
type BookRead = { kind: "title"; title: string } | { kind: "book-deleted" } | { kind: "failed" };

/** The book behind a 404 scene: its answer, or null when the check itself
 *  could not run (a refusal or an outage). */
async function readBook(bookId: string): Promise<{ ok: boolean; status: number } | null> {
  try {
    return await fetch(`/api/writing/novels/${encodeURIComponent(bookId)}`, { headers: { accept: "application/json" } });
  } catch {
    return null;
  }
}

/** One JSON read of the server's current context: the parsed body, or the
 *  named refusal a 404 is. */
async function readJson(url: string): Promise<{ kind: "data"; data: Record<string, unknown> } | { kind: "missing" } | { kind: "failed" }> {
  try {
    const response = await fetch(url, { headers: { accept: "application/json" } });
    if (response.status === 404) return { kind: "missing" };
    if (!response.ok) return { kind: "failed" };
    const data = await response.json();
    if (typeof data !== "object" || data === null) return { kind: "failed" };
    return { kind: "data", data: data as Record<string, unknown> };
  } catch {
    return { kind: "failed" };
  }
}

/** The compare's one read: the scene as the server holds it right now.
 *  A deleted scene or book is named only on the observed 404s — a refusal
 *  or an outage names the comparison impossible, never a maybe. */
async function readScene(row: RecoveryRow): Promise<SceneRead> {
  const read = await readJson(`/api/writing/scenes/${encodeURIComponent(row.sceneId)}`);
  if (read.kind === "data") {
    const data = read.data;
    return {
      kind: "scene",
      server: {
        body: String(data.body ?? ""),
        version: typeof data.body_version === "string" ? data.body_version : null,
        title: typeof data.title === "string" ? data.title : null,
        chapterId: typeof data.chapter_id === "string" ? data.chapter_id : null,
      },
    };
  }
  if (read.kind !== "missing") return { kind: "failed" };
  const book = await readBook(row.bookId);
  if (book?.status === 404) return { kind: "book-deleted" };
  if (book?.ok) return { kind: "scene-deleted" };
  return { kind: "failed" };
}

/** The chapter's current book: the server's novel id, never the draft's
 *  remembered one. */
async function readChapter(chapterId: string | null): Promise<ChapterRead> {
  if (chapterId === null) return { kind: "failed" };
  const read = await readJson(`/api/writing/chapters/${encodeURIComponent(chapterId)}`);
  if (read.kind === "missing") return { kind: "book-deleted" };
  if (read.kind === "failed" || typeof read.data.novel_id !== "string") return { kind: "failed" };
  return { kind: "novel", novelId: read.data.novel_id };
}

/** The current book's name from the server, read through the novel id the
 *  scene's chapter names now. */
async function readCurrentBook(novelId: string): Promise<BookRead> {
  const read = await readJson(`/api/writing/novels/${encodeURIComponent(novelId)}`);
  if (read.kind === "missing") return { kind: "book-deleted" };
  if (read.kind === "failed" || typeof read.data.title !== "string") return { kind: "failed" };
  return { kind: "title", title: read.data.title };
}

function showCompareFailed(deps: ReaderDeps): void {
  show(deps, navigator.onLine ? say(deps, "compareFailed") : say(deps, "offlineNote"), "error");
}

/** A new comparison starts on a clean card: the previous comparison and
 *  its Apply door are gone until every context read has succeeded. */
function clearComparison(group: RecoveryGroup): void {
  const diff = group.card?.querySelector(".draft__diff") as HTMLElement | null;
  if (!diff) return;
  diff.replaceChildren();
  diff.hidden = true;
}

/** The compare: the scene and its current book context from the server
 *  before any Apply is offered — a book context that cannot be read makes
 *  the comparison impossible. */
async function compare(deps: ReaderDeps, group: RecoveryGroup, row: RecoveryRow): Promise<void> {
  clearComparison(group);
  show(deps, say(deps, "offlineNote"), "warning");
  const read = await readScene(row);
  if (read.kind === "book-deleted") {
    show(deps, say(deps, "bookDeleted"), "error");
    return;
  }
  if (read.kind === "scene-deleted") {
    show(deps, say(deps, "sceneDeleted"), "warning");
    return;
  }
  if (read.kind === "failed") {
    showCompareFailed(deps);
    return;
  }
  const chapter = await readChapter(read.server.chapterId);
  if (chapter.kind === "book-deleted") {
    show(deps, say(deps, "bookDeleted"), "error");
    return;
  }
  if (chapter.kind === "failed") {
    showCompareFailed(deps);
    return;
  }
  const book = await readCurrentBook(chapter.novelId);
  if (book.kind === "book-deleted") {
    show(deps, say(deps, "bookDeleted"), "error");
    return;
  }
  if (book.kind === "failed") {
    showCompareFailed(deps);
    return;
  }
  showDiff(deps, group, row, read.server, book.title);
}

/** The card takes the names the server holds now — the current book first,
 *  then the scene's own current title when the answer carried one. */
function showContext(_deps: ReaderDeps, group: RecoveryGroup, server: ServerScene, bookTitle: string): void {
  const bookName = group.card?.querySelector(".draft__book");
  if (bookName) bookName.textContent = bookTitle;
  if (!server.title) return;
  const sceneName = group.card?.querySelector(".draft__scene");
  if (sceneName) sceneName.textContent = server.title;
}

/** The two sides of the comparison on the card, then the decision: nothing
 *  to do when the texts agree, the apply door under the differing-text note
 *  otherwise. */
function showDiff(deps: ReaderDeps, group: RecoveryGroup, row: RecoveryRow, server: ServerScene, bookTitle: string): void {
  const diff = group.card?.querySelector(".draft__diff") as HTMLElement | null;
  if (!diff) return;
  diff.replaceChildren();
  diff.hidden = false;
  const before = el("div", "draft__side", "");
  before.append(el("p", "draft__sideTitle", deps.copy.currentVersion), draftText(deps.copy.read, server.body));
  const after = el("div", "draft__side", "");
  after.append(el("p", "draft__sideTitle", deps.copy.draftVersion), draftText(deps.copy.read, row.text));
  diff.append(before, after);
  showContext(deps, group, server, bookTitle);
  if (server.body === row.text) {
    show(deps, say(deps, "sameText"), "warning");
    return;
  }
  show(deps, say(deps, "differs"), "warning");
  diff.append(applyButton(deps, group, row, server));
}

function applyButton(deps: ReaderDeps, group: RecoveryGroup, row: RecoveryRow, server: ServerScene): HTMLButtonElement {
  const button = el("button", undefined, deps.copy.apply);
  button.type = "button";
  button.className = "draft__apply";
  button.addEventListener("click", () => applyDraft(deps, group, row, server, button));
  return button;
}

/** The stored sequence is re-read just before the write: an editor that
 *  came back between compare and apply must not be overwritten silently. */
async function selectionDrifted(deps: ReaderDeps, group: RecoveryGroup): Promise<boolean> {
  try {
    const selection = await deps.io.readSelection(group.rows.map((item) => item.sessionId));
    return group.rows.some((item) => {
      const stored = selection.drafts[item.sessionId];
      const writer = selection.writers[item.sessionId];
      return !stored ||
        stored.sequence !== item.sequence ||
        stored.text !== item.text ||
        !writer ||
        writer.watermark !== item.sequence;
    });
  } catch {
    return true;
  }
}

function putBody(row: RecoveryRow, server: ServerScene): Record<string, unknown> {
  return server.version === null || server.version === undefined
    ? { body: row.text }
    : { body: row.text, expected_version: server.version };
}

/** The recovery apply's own endpoint: POST, never the ordinary PUT. An
 *  older server lacks the route and answers 404 before any prose changes;
 *  any non-2xx keeps the draft and names the refusal. */
async function putDraft(row: RecoveryRow, server: ServerScene): Promise<boolean> {
  try {
    const response = await fetch(`/api/writing/scenes/${encodeURIComponent(row.sceneId)}/recovery-apply`, {
      method: "POST",
      headers: { "content-type": "application/json", accept: "application/json" },
      body: JSON.stringify(putBody(row, server)),
    });
    return response.ok;
  } catch {
    return false;
  }
}

/** Re-render the stored drafts from the store's truth after a landed apply
 *  or a refusal. A store that throws again never escapes the handler: the
 *  note names that the cards could not be reloaded. */
async function refreshCards(deps: ReaderDeps): Promise<void> {
  try {
    render(deps, await deps.store.listDrafts());
  } catch {
    show(deps, say(deps, "cleanupRefreshFailed"), "error");
  }
}

/** A landed apply's local cleanup: retire the group, or name why it could
 *  not and re-render the store's truth. */
async function retireGroup(deps: ReaderDeps, group: RecoveryGroup): Promise<void> {
  try {
    if (await removeGroup(deps, group.rows) === false) {
      await nameCleanupRefusal(deps, group);
      await refreshCards(deps);
      focusAfterRemoval(deps);
      return;
    }
    removeCards(group);
    if (!deps.list.querySelector(".draft")) render(deps, []);
    focusAfterRemoval(deps);
  } catch {
    show(deps, say(deps, "cleanupFailed"), "error");
    await refreshCards(deps);
    focusAfterRemoval(deps);
  }
}

async function nameCleanupRefusal(deps: ReaderDeps, group: RecoveryGroup): Promise<void> {
  if (await selectionAlreadyGone(deps, group.rows)) {
    show(deps, say(deps, "alreadyRemoved"), "warning");
  } else {
    show(deps, say(deps, "cleanupFailed"), "error");
  }
}

/** A refused apply met a moved draft: re-read the stored drafts so the
 *  stale card/group is replaced by the store's truth and a fresh comparison
 *  is required; a failing read keeps the card exportable and names the
 *  storage. */
async function refreshAfterDrift(deps: ReaderDeps): Promise<void> {
  show(deps, say(deps, "drift"), "error");
  try {
    render(deps, await deps.store.listDrafts());
    focusAfterRemoval(deps);
  } catch {
    show(deps, say(deps, "driftRefreshFailed"), "warning");
  }
}

/** The pending-edit guard: a live editor with unsaved text (or a check that
 *  cannot be established) refuses the apply before any request goes out. */
async function pendingEditRefuses(deps: ReaderDeps, row: RecoveryRow): Promise<boolean> {
  try {
    return await deps.io.readPendingEdit(row.sceneId);
  } catch {
    return true;
  }
}

async function applyDraft(
  deps: ReaderDeps,
  group: RecoveryGroup,
  row: RecoveryRow,
  server: ServerScene,
  button: HTMLButtonElement,
): Promise<void> {
  button.disabled = true;
  if (await selectionDrifted(deps, group)) {
    await refreshAfterDrift(deps);
    button.disabled = false;
    return;
  }
  if (await pendingEditRefuses(deps, row)) {
    show(deps, say(deps, "pendingEdit"), "warning");
    button.disabled = false;
    return;
  }
  if (!(await putDraft(row, server))) {
    show(deps, say(deps, "applyFailed"), "error");
    button.disabled = false;
    return;
  }
  await retireGroup(deps, group);
}

type ProtectionUi = {
  input: HTMLInputElement;
  dialog: HTMLElement;
  cancel: HTMLButtonElement;
  confirm: HTMLButtonElement;
  sync: () => void;
};

/** The writing-owned protection switch: switching it off explains what
 *  removal means, requires the confirmation, and purges this profile's
 *  copies through the store's own confirmed disable. */
function protectionSwitch(deps: ReaderDeps, enabled: boolean): { label: HTMLElement; dialog: HTMLElement } {
  const label = el("label", "reader__switch");
  const input = document.createElement("input");
  input.type = "checkbox";
  input.setAttribute("role", "switch");
  input.setAttribute("aria-checked", String(enabled));
  input.checked = enabled;
  label.append(input, el("span", undefined, deps.copy.policy));
  const dialog = el("div", "reader__confirm");
  dialog.setAttribute("role", "alertdialog");
  dialog.setAttribute("aria-modal", "true");
  dialog.setAttribute("aria-labelledby", "reader-confirm-title");
  dialog.hidden = true;
  const title = el("h2", "reader__confirmTitle", deps.copy.disable);
  title.id = "reader-confirm-title";
  const cancel = el("button", "reader__cancel", deps.copy.keep);
  cancel.type = "button";
  const confirm = el("button", "reader__confirmBtn", deps.copy.confirmDisable);
  confirm.type = "button";
  dialog.append(title, el("p", "reader__confirmBody", deps.copy.sharedDevice), cancel, confirm);
  const sync = () => input.setAttribute("aria-checked", String(input.checked));
  const ui: ProtectionUi = { input, dialog, cancel, confirm, sync };
  input.addEventListener("change", () => onProtectionChange(deps, ui));
  cancel.addEventListener("click", () => closeProtectionDialog(deps, ui));
  dialog.addEventListener("keydown", (event) => onConfirmKeydown(deps, ui, event));
  confirm.addEventListener("click", () => onConfirmDisable(deps, ui));
  return { label, dialog };
}

async function onProtectionChange(deps: ReaderDeps, ui: ProtectionUi): Promise<void> {
  const { input, dialog, cancel } = ui;
  if (!input.checked) {
    dialog.hidden = false;
    deps.main.inert = true;
    cancel.focus();
    return;
  }
  // Switching on is the switch's own door: a fresh policy epoch, then
  // every open editor follows the storage key and re-opens its capture.
  input.disabled = true;
  try {
    await deps.store.setDraftProtection(true);
    deps.announcePolicyChange();
  } catch {
    input.checked = false;
    show(deps, say(deps, "storageBlocked"), "error");
  } finally {
    input.disabled = false;
    ui.sync();
  }
}

function closeProtectionDialog(deps: ReaderDeps, ui: ProtectionUi): void {
  ui.dialog.hidden = true;
  deps.main.inert = false;
  ui.input.checked = true;
  ui.sync();
  ui.input.focus();
}

function onConfirmKeydown(deps: ReaderDeps, ui: ProtectionUi, event: KeyboardEvent): void {
  if (event.key === "Escape") {
    event.stopPropagation();
    closeProtectionDialog(deps, ui);
    return;
  }
  if (event.key !== "Tab") return;
  // The dialog owns the keyboard: Tab cycles its two doors, the page
  // behind stays inert until the question is answered.
  const doors = [ui.cancel, ui.confirm];
  const at = doors.indexOf(document.activeElement as HTMLButtonElement);
  event.preventDefault();
  const next = (at + (event.shiftKey ? doors.length - 1 : 1)) % doors.length;
  doors[next]?.focus();
}

/** Another open reader confirmed the profile purge: re-read the store's
 *  truth and re-render here too. A failing read clears the cards so the
 *  purged text is neither shown nor exportable, and names the storage. */
async function refreshAfterPurge(deps: ReaderDeps): Promise<void> {
  try {
    render(deps, await deps.store.listDrafts());
  } catch {
    deps.list.replaceChildren();
    show(deps, say(deps, "storageBlocked"), "error");
  }
}

async function onConfirmDisable(deps: ReaderDeps, ui: ProtectionUi): Promise<void> {
  ui.confirm.disabled = true;
  try {
    await deps.store.setDraftProtection(false);
    deps.announcePolicyChange();
    deps.io.announcePurge?.();
    deps.main.inert = false;
    ui.dialog.hidden = true;
    ui.input.checked = false;
    render(deps, []);
    focusAfterRemoval(deps);
  } catch {
    show(deps, say(deps, "purgeFailed"), "error");
    ui.input.checked = true;
  } finally {
    ui.confirm.disabled = false;
  }
}

/** The reader page: the note, the card list and the protection switch,
 *  wired against the injected elements, the store's own operations and the
 *  guarded selection read. The boot entry passes the real ones. */
export function createReaderPage(deps: ReaderDeps): ReaderPage {
  deps.io.onPurge?.(() => {
    void refreshAfterPurge(deps);
  });
  return {
    show: show.bind(null, deps),
    card: card.bind(null, deps),
    render: render.bind(null, deps),
    compare: compare.bind(null, deps),
    protectionSwitch: protectionSwitch.bind(null, deps),
    focusAfterRemoval: focusAfterRemoval.bind(null, deps),
    selectionAlreadyGone: selectionAlreadyGone.bind(null, deps),
  };
}
