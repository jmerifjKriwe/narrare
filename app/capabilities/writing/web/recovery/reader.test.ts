// @vitest-environment jsdom
/**
 * The recovery reader's boot entry (reader.js) against the mocked store and
 * the build-time catalogs as globals: the page paints the chosen language,
 * renders the store's drafts, mounts the protection switch only when the
 * store answers, names the honest limit on a refused read, and posts its
 * one ready message only under the worker's control. Needs jsdom: the boot
 * queries the page's elements and reads window/navigator/localStorage.
 */
import { IDBFactory } from "@shell/lib/test/indexedDb";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { RecoveryRow } from "./readerCore";

vi.mock("../draftStore", () => ({
  listDrafts: vi.fn(async () => [] as RecoveryRow[]),
  discardDraftGroup: vi.fn(async () => true),
  readDraftPolicy: vi.fn(async () => ({ installationId: "i1", enabled: true, policyEpoch: 0 })),
  setDraftProtection: vi.fn(async () => {}),
}));

const COPY = {
  readerTitle: "Entwürfe retten — ohne Server",
  readerIntro: "Nur für dieses Browserprofil. Zum Vergleichen wird eine Verbindung benötigt.",
  limit: "Offline-Rettung nicht bereit. HTTPS oder localhost und lokalen Speicher prüfen.",
  storageBlocked: "Der lokale Entwurfsspeicher ist nicht verfügbar.",
  offlineNote: "Der Server ist nicht erreichbar. Prüfen Sie Verbindung und Basisversion erst wieder online.",
  policy: "Entwürfe lokal sichern",
  readerEmpty: "Keine Entwürfe auf diesem Gerät.",
  read: "Entwurf lesen",
  export: "Szenentext exportieren",
  storedFilename: "entwurf",
  groupNote: "Identischer Text in mehreren Sitzungen.",
  discard: "Verwerfen",
  compare: "Mit dem Server vergleichen",
  differs: "Der Text auf dem Server weicht vom Entwurf ab — bitte unten vergleichen und entscheiden.",
  drift: "Entwurf geändert. Bitte neu auswählen.",
  pendingEdit: "Eine ungesicherte Bearbeitung ist noch offen — bitte erst speichern oder verwerfen.",
};

const draft = (): RecoveryRow => ({
  bookId: "b1", sceneId: "s1", sessionId: "w1",
  bookTitle: "Das Buch", sceneTitle: "Die Szene",
  sequence: 3, capturedAt: 1766000000000, text: "Prosa des Entwurfs",
});

/** The page skeleton the boot entry queries, the build-time globals, and
 *  the environment jsdom has to be told about. */
async function boot(overrides: {
  drafts?: RecoveryRow[];
  policy?: { enabled: boolean } | Error;
  secure?: boolean;
  controlled?: boolean;
  online?: boolean;
  heldLocks?: string[];
} = {}) {
  vi.resetModules();
  vi.stubGlobal("READER_CATALOGS", { de: COPY });
  vi.stubGlobal("READER_SOURCE", "de");
  vi.stubGlobal("isSecureContext", overrides.secure ?? false);
  vi.stubGlobal("navigator", {
    serviceWorker: overrides.controlled === undefined ? undefined : { controller: overrides.controlled ? {} : null },
    onLine: overrides.online ?? true,
    locks: {
      query: async () => ({ held: (overrides.heldLocks ?? []).map((name) => ({ name })) }),
    },
  });
  const store = await import("../draftStore");
  if (overrides.drafts) {
    (store.listDrafts as ReturnType<typeof vi.fn>).mockResolvedValue(overrides.drafts);
  }
  if (overrides.policy === undefined) {
    (store.readDraftPolicy as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("no store"));
  } else if (overrides.policy instanceof Error) {
    (store.readDraftPolicy as ReturnType<typeof vi.fn>).mockRejectedValue(overrides.policy);
  } else {
    (store.readDraftPolicy as ReturnType<typeof vi.fn>).mockResolvedValue({
      installationId: "i1", enabled: overrides.policy.enabled, policyEpoch: 0,
    });
  }
  document.body.innerHTML = `
    <p id="reader-note" role="status" hidden></p>
    <main class="reader">
      <h1 id="reader-heading" class="reader__title"></h1>
      <p id="reader-intro" class="reader__intro"></p>
      <section id="reader-list" class="reader__list"></section>
    </main>`;
  const postMessage = vi.spyOn(window.parent, "postMessage").mockImplementation(() => {});
  await import("./reader");
  await vi.waitFor(() => expect(
    overrides.drafts
      ? document.querySelector("#reader-list")!.hasChildNodes()
      : true,
  ).toBe(true));
  return {
    store,
    postMessage,
    note: document.querySelector<HTMLElement>("#reader-note")!,
    list: document.querySelector<HTMLElement>("#reader-list")!,
    heading: document.querySelector<HTMLElement>("#reader-heading")!,
    switchInput: () => document.querySelector<HTMLInputElement>("input[role='switch']"),
    controlled: () => document.documentElement.dataset.controlled,
  };
}

describe("the boot entry", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("paints the title and intro in the stored language and renders the store's drafts", async () => {
    const page = await boot({
      secure: true,
      drafts: [draft()],
      policy: { enabled: true },
    });
    expect(page.heading.textContent).toBe(COPY.readerTitle);
    expect(document.querySelector("#reader-intro")!.textContent).toBe(COPY.readerIntro);
    expect(document.documentElement.lang).toBe("de");
    expect(page.list.querySelectorAll("article.draft")).toHaveLength(1);
    // The switch mounts: the store answered. Confirming its disable
    // purges through the store and announces the fresh epoch.
    const input = page.switchInput()!;
    input.checked = false;
    input.dispatchEvent(new Event("change"));
    const dialog = document.querySelector(".reader__confirm") as HTMLElement;
    expect(dialog.hidden).toBe(false);
    (dialog.querySelector(".reader__confirmBtn") as HTMLButtonElement).click();
    await vi.waitFor(() => expect(page.store.setDraftProtection).toHaveBeenCalledWith(false));
    await vi.waitFor(() => expect(page.switchInput()!.checked).toBe(false));
    expect(page.list.textContent).toBe(COPY.readerEmpty);
    // No worker controls this document: no generation, no ready message.
    expect(page.controlled()).toBe("false");
    expect(page.postMessage).not.toHaveBeenCalled();
  });

  it("a fresh profile with a refused read names the limit — and creates nothing", async () => {
    vi.resetModules();
    vi.stubGlobal("READER_CATALOGS", { de: COPY });
    vi.stubGlobal("READER_SOURCE", "de");
    vi.stubGlobal("isSecureContext", false);
    vi.stubGlobal("navigator", {});
    // The store import follows resetModules: this boot runs against the
    // fresh mock, whose read is refused here.
    const store = await import("../draftStore");
    (store.listDrafts as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("unavailable"));
    document.body.innerHTML = `<p id="reader-note" role="status" hidden></p>
      <main class="reader"><h1 id="reader-heading"></h1><p id="reader-intro"></p>
      <section id="reader-list" class="reader__list"></section></main>`;
    await import("./reader");
    await vi.waitFor(() => expect(document.querySelector<HTMLElement>("#reader-note")!.hidden).toBe(false));
    const note = document.querySelector<HTMLElement>("#reader-note")!;
    // An address no worker can ever prepare: the limit is the context, and
    // nothing pretends to prepare — no switch, no cards, no database.
    expect(note.textContent).toBe(COPY.limit);
    expect(note.dataset.tone).toBe("warning");
    expect(document.querySelector("input[role='switch']")).toBeNull();
    expect(document.querySelector("#reader-list")!.hasChildNodes()).toBe(false);
  });

  it("the guarded apply refuses as drift on a profile the editor never prepared", async () => {
    // jsdom has no IndexedDB: the package provides it, and the editor's
    // real schema is created first (version 1, empty) so the reader's
    // versionless open finds the stores its guarded read runs on.
    const factory = new IDBFactory();
    vi.stubGlobal("indexedDB", factory);
    await new Promise<void>((resolve, reject) => {
      const request = factory.open("narrare-writing-drafts", 1);
      request.onupgradeneeded = () => {
        const db = request.result;
        for (const name of ["writers", "drafts"]) db.createObjectStore(name, { keyPath: "sessionId" });
      };
      request.onsuccess = () => {
        request.result.close();
        resolve();
      };
      request.onerror = () => reject(request.error);
    });
    const page = await boot({
      secure: false,
      controlled: true,
      drafts: [draft()],
      policy: new Error("no store"),
    });
    // Unprepared context, readable copies: the limit names the context, and
    // the policy is not asked — no switch mounts.
    expect(page.note.textContent).toBe(COPY.limit);
    expect(page.switchInput()).toBeNull();

    const stubFetch = () => vi.stubGlobal("fetch", vi.fn(async (url: string, init?: { method?: string }) => {
      if (init?.method === "POST") return { ok: true, status: 200 };
      if (url === "/api/writing/chapters/ch1") return { ok: true, status: 200, json: async () => ({ novel_id: "n1" }) };
      if (url === "/api/writing/novels/n1") return { ok: true, status: 200, json: async () => ({ title: "Das Buch" }) };
      return { ok: true, status: 200, json: async () => ({ body: "Neuere Prosa", body_version: "v7", chapter_id: "ch1" }) };
    }));
    const compareAndApply = async () => {
      stubFetch();
      (page.list.querySelector(".draft__actions button:last-child") as HTMLButtonElement).click();
      await vi.waitFor(() => expect(page.note.textContent).toBe(COPY.differs));
      const applyButton = page.list.querySelector(".draft__apply") as HTMLButtonElement;
      expect(applyButton).not.toBeNull();
      applyButton.click();
      await vi.waitFor(() => expect(page.note.textContent).toBe(COPY.drift));
      await vi.waitFor(() => expect(applyButton.disabled).toBe(false));
    };
    // The guarded re-read runs its real transaction over the editor's
    // schema: this profile has no stored row, so the selection is drift.
    await compareAndApply();
    // A database without the editor's stores: the NotFound answer is the
    // store's truth, and nothing is written.
    const storeless = new IDBFactory();
    vi.stubGlobal("indexedDB", storeless);
    await new Promise<void>((resolve, reject) => {
      const request = storeless.open("narrare-writing-drafts", 1);
      request.onsuccess = () => {
        request.result.close();
        resolve();
      };
      request.onerror = () => reject(request.error);
    });
    await compareAndApply();
    // The same refusal when the storage itself is missing.
    vi.stubGlobal("indexedDB", undefined);
    await compareAndApply();
  });

  it("a held pending-edit lock on the scene refuses the apply before any request", async () => {
    const page = await boot({
      secure: true,
      controlled: true,
      drafts: [draft()],
      policy: { enabled: true },
      heldLocks: ["narrare-writing-pending:s1"],
    });
    // The stored selection matches the card the reader rendered: the row
    // is really in the store, so only the pending-edit guard stands in the
    // way of the apply.
    const factory = new IDBFactory();
    vi.stubGlobal("indexedDB", factory);
    await new Promise<void>((resolve, reject) => {
      const request = factory.open("narrare-writing-drafts", 1);
      request.onupgradeneeded = () => {
        const db = request.result;
        for (const name of ["writers", "drafts"]) db.createObjectStore(name, { keyPath: "sessionId" });
      };
      request.onsuccess = () => {
        const db = request.result;
        const tx = db.transaction(["writers", "drafts"], "readwrite");
        tx.objectStore("writers").put({ sessionId: "w1", watermark: 3 });
        tx.objectStore("drafts").put({
          sessionId: "w1", sequence: 3, capturedAt: 1766000000000, text: "Prosa des Entwurfs", baseRevision: null,
        });
        tx.oncomplete = () => {
          db.close();
          resolve();
        };
        tx.onerror = () => reject(tx.error);
      };
      request.onerror = () => reject(request.error);
    });
    const fetched: Array<{ url: string; method?: string }> = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: { method?: string }) => {
      fetched.push({ url, ...(init?.method ? { method: init.method } : {}) });
      if (url === "/api/writing/chapters/ch1") return { ok: true, status: 200, json: async () => ({ novel_id: "n1" }) };
      if (url === "/api/writing/novels/n1") return { ok: true, status: 200, json: async () => ({ title: "Das Buch" }) };
      return { ok: true, status: 200, json: async () => ({ body: "Neuere Prosa", body_version: "v7", chapter_id: "ch1" }) };
    }));
    (page.list.querySelector(".draft__actions button:last-child") as HTMLButtonElement).click();
    await vi.waitFor(() => expect(page.note.textContent).toBe(COPY.differs));
    const applyButton = page.list.querySelector(".draft__apply") as HTMLButtonElement;
    applyButton.click();
    await vi.waitFor(() => expect(page.note.textContent).toBe(COPY.pendingEdit));
    // No apply request left the reader; the draft stays, the button re-arms.
    expect(fetched.some((call) => call.method === "POST")).toBe(false);
    expect(page.list.querySelectorAll("article.draft")).toHaveLength(1);
    await vi.waitFor(() => expect(applyButton.disabled).toBe(false));
  });

  it("another reader's confirmed purge on the channel re-reads the store and clears this reader's list", async () => {
    const channels: Array<{ name: string; posted: unknown[]; receive: (data: unknown) => void }> = [];
    class ChannelDouble {
      readonly listeners: Array<(event: { data: unknown }) => void> = [];
      readonly posted: unknown[] = [];
      constructor(readonly name: string) {
        channels.push({
          name,
          posted: this.posted,
          receive: (data) => {
            for (const listener of [...this.listeners]) listener({ data });
          },
        });
      }
      postMessage(data: unknown) {
        this.posted.push(data);
      }
      addEventListener(type: string, listener: (event: { data: unknown }) => void) {
        if (type === "message") this.listeners.push(listener);
      }
      removeEventListener(_type: string, listener: (event: { data: unknown }) => void) {
        const at = this.listeners.indexOf(listener);
        if (at >= 0) this.listeners.splice(at, 1);
      }
      close() {}
    }
    vi.stubGlobal("BroadcastChannel", ChannelDouble);
    const page = await boot({ secure: true, controlled: true, drafts: [draft()], policy: { enabled: true } });
    expect(page.list.querySelectorAll("article.draft")).toHaveLength(1);
    expect(channels).toHaveLength(1);
    (page.store.listDrafts as ReturnType<typeof vi.fn>).mockResolvedValue([]);
    // A stranger's message is ignored; the profile purge is answered.
    channels[0]!.receive({ type: "something-else" });
    expect(page.list.querySelectorAll("article.draft")).toHaveLength(1);
    channels[0]!.receive({ type: "profile-purge" });
    await vi.waitFor(() => expect(page.list.querySelectorAll("article.draft")).toHaveLength(0));
    expect(page.list.textContent).toBe(COPY.readerEmpty);
  });

  it("confirming the switch off announces the profile purge on the channel", async () => {
    const posted: unknown[] = [];
    class ChannelDouble {
      postMessage(data: unknown) {
        posted.push(data);
      }
      addEventListener() {}
      removeEventListener() {}
      close() {}
    }
    vi.stubGlobal("BroadcastChannel", ChannelDouble);
    const page = await boot({ secure: true, controlled: true, drafts: [draft()], policy: { enabled: true } });
    await vi.waitFor(() => expect(page.switchInput()).not.toBeNull());
    const input = page.switchInput()!;
    input.checked = false;
    input.dispatchEvent(new Event("change"));
    const dialog = document.querySelector(".reader__confirm") as HTMLElement;
    (dialog.querySelector(".reader__confirmBtn") as HTMLButtonElement).click();
    await vi.waitFor(() => expect(page.store.setDraftProtection).toHaveBeenCalledWith(false));
    await vi.waitFor(() => expect(posted).toContainEqual({ type: "profile-purge" }));
  });

  it("under worker control and offline the note names the outage and the reader announces itself", async () => {
    const page = await boot({
      secure: true,
      controlled: true,
      online: false,
      drafts: [draft()],
      policy: { enabled: true },
    });
    expect(page.note.textContent).toBe(COPY.offlineNote);
    expect(page.note.dataset.tone).toBe("warning");
    expect(page.controlled()).toBe("true");
    // One ready message, after boot ran, for the frame that waits on it.
    expect(page.postMessage).toHaveBeenCalledWith("reader-ready", window.location.origin);
  });
});
