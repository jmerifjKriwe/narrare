// @vitest-environment jsdom
/**
 * The recovery reader's core, on the injected page: the grouping, the exact
 * UTF-8 export bytes, the card's discard and compare decisions, the current
 * book context, the pending-edit precondition and the protection switch —
 * the outcomes a reader user can observe, with the store, the guarded
 * selection read and the pending-edit check as the doubles the boot entry
 * (reader.js) injects. Needs jsdom for the DOM, Blob and focus.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createReaderPage, formatWhen, groupDrafts, nameOf, type RecoveryRow } from "./readerCore";

// The reader's copy is the source catalog's own text — the tests assert the
// note the user is shown, not a test-local wording.
const COPY: Record<string, string> = {
  alreadyRemoved: "Entwurf bereits entfernt — nichts mehr zu verwerfen.",
  apply: "Übernehmen",
  applyFailed: "Der Server hat die Übernahme abgelehnt — der Entwurf bleibt erhalten.",
  bookDeleted: "Das Buch wurde auf dem Server gelöscht. Eine Neuanlage erfolgt nicht automatisch.",
  cleanupFailed: "Die Übernahme ist gelandet — das lokale Aufräumen scheiterte.",
  cleanupRefreshFailed: "Die Übernahme ist gelandet, aber die Karten ließen sich nicht neu laden — bitte erneut versuchen.",
  compare: "Mit dem Server vergleichen",
  compareFailed: "Der Vergleich ist nicht möglich — der Server ist nicht erreichbar.",
  confirmDisable: "Löschen und deaktivieren",
  differs: "Der Text auf dem Server weicht vom Entwurf ab — bitte unten vergleichen und entscheiden.",
  currentVersion: "Gespeicherte Fassung",
  disable: "Alle lokalen Entwürfe löschen und Sicherung ausschalten?",
  discard: "Verwerfen",
  discardFailed: "Das Verwerfen ist fehlgeschlagen — der Entwurf bleibt erhalten.",
  discardGroup: "Gruppe verwerfen",
  draftVersion: "Entwurf",
  drift: "Entwurf geändert. Bitte neu auswählen.",
  driftRefreshFailed: "Der Entwurf wurde geändert, aber der lokale Speicher antwortet nicht — bitte erneut versuchen; der Entwurf bleibt exportierbar.",
  groupNote: "Identischer Text in mehreren Sitzungen.",
  keep: "Behalten",
  offlineNote: "Der Server ist nicht erreichbar. Prüfen Sie Verbindung und Basisversion erst wieder online.",
  pendingEdit: "Eine ungesicherte Bearbeitung ist noch offen — bitte erst speichern oder verwerfen.",
  policy: "Entwürfe lokal sichern",
  purgeFailed: "Das Löschen der Kopien ist fehlgeschlagen — die Kopien bleiben erhalten.",
  read: "Entwurf lesen",
  readerEmpty: "Keine Entwürfe auf diesem Gerät.",
  sameText: "Identisch mit dem Server — nichts zu übernehmen.",
  sceneDeleted: "Die Szene wurde auf dem Server gelöscht. Der Entwurf bleibt erhalten.",
  sharedDevice: "Lokale Kopien bleiben auf diesem Gerät; andere Personen an diesem Browser könnten sie lesen.",
  storageBlocked: "Der lokale Entwurfsspeicher ist nicht verfügbar.",
  storedFilename: "entwurf",
};

const CAPTURED_AT = 1766000000000;

function draft(overrides: Partial<RecoveryRow> = {}): RecoveryRow {
  return {
    bookId: "b1",
    sceneId: "s1",
    sessionId: "w1",
    bookTitle: "Das Buch",
    sceneTitle: "Die Szene",
    sequence: 3,
    capturedAt: CAPTURED_AT,
    text: "Prosa des Entwurfs",
    ...overrides,
  };
}

/** The page skeleton the boot entry queries, the injected store and the
 *  guarded selection read as named doubles. */
function mount(overrides: {
  store?: Record<string, unknown>;
  io?: Record<string, unknown>;
} = {}) {
  document.body.innerHTML = `
    <p id="reader-note" role="status" hidden></p>
    <main class="reader">
      <h1 id="reader-heading" class="reader__title" tabindex="-1"></h1>
      <p id="reader-intro" class="reader__intro"></p>
      <section id="reader-list" class="reader__list"></section>
    </main>`;
  const store = {
    listDrafts: vi.fn(async () => [] as RecoveryRow[]),
    discardDraftGroup: vi.fn(async () => true),
    setDraftProtection: vi.fn(async () => undefined),
    ...overrides.store,
  };
  const io = {
    readSelection: vi.fn(async () => ({ drafts: {}, writers: {} })),
    readPendingEdit: vi.fn(async () => false),
    ...overrides.io,
  };
  const announcePolicyChange = vi.fn();
  const page = createReaderPage({
    copy: COPY,
    lang: "de",
    note: document.querySelector<HTMLElement>("#reader-note")!,
    list: document.querySelector<HTMLElement>("#reader-list")!,
    heading: document.querySelector<HTMLElement>("#reader-heading")!,
    main: document.querySelector<HTMLElement>("main.reader")!,
    store: store as never,
    io: io as never,
    announcePolicyChange,
  });
  const putCalls: Array<{ url: string; body: unknown }> = [];
  return { page, store, io, announcePolicyChange, putCalls };
}

const note = () => document.querySelector<HTMLElement>("#reader-note")!;
const cards = () => [...document.querySelectorAll("#reader-list article.draft")];
const buttonOf = (card: Element, selector: string) =>
  card.querySelector(selector) as HTMLButtonElement;
const shown = () => ({ text: note().textContent, tone: note().dataset.tone });

/** The compare stub the compare decisions run against: a scene answer per
 *  URL, everything else refused. Named as the double it is. */
function serve(handler: (url: string) => unknown) {
  const fetchDouble = vi.fn(async (url: string) => handler(url));
  vi.stubGlobal("fetch", fetchDouble);
  return fetchDouble;
}

function okJson(body: Record<string, unknown>) {
  return { ok: true, status: 200, json: async () => body };
}

function status(status: number) {
  return { ok: false, status };
}

describe("groupDrafts — the collapse of identical text", () => {
  it("collapses identical text for one scene and keeps every session identity", () => {
    const first = draft({ sessionId: "w1", capturedAt: 1000 });
    const second = draft({ sessionId: "w2", capturedAt: 2000 });
    const groups = groupDrafts([first, second]);
    expect(groups).toHaveLength(1);
    expect(groups[0]!.rows.map((row) => row.sessionId)).toEqual(["w2", "w1"]);
  });

  it("keeps different texts and different scenes apart, newest capture first", () => {
    const newer = draft({ sceneId: "s2", text: "Andere Prosa", capturedAt: 3000 });
    const older = draft({ capturedAt: 1000 });
    const groups = groupDrafts([older, newer]);
    expect(groups.map((group) => group.key)).toEqual([
      "b1:s2:Andere Prosa",
      "b1:s1:Prosa des Entwurfs",
    ]);
  });

  it("names the card from the stored titles, falling back to the ids", () => {
    expect(nameOf(draft())).toEqual({ book: "Das Buch", scene: "Die Szene" });
    expect(nameOf(draft({ bookTitle: undefined, sceneTitle: undefined }))).toEqual({
      book: "b1",
      scene: "s1",
    });
  });

  it("formats the capture time in the reader's language", () => {
    expect(formatWhen(CAPTURED_AT, "de")).toMatch(/\d{2}\.\d{2}\.\d{4}/);
  });

  it("falls back to the ISO form when the stored language cannot format a date", () => {
    // A corrupt stored language is a range error to Intl; the card still
    // names the capture time instead of failing the whole render.
    expect(formatWhen(CAPTURED_AT, "not a language tag")).toBe(new Date(CAPTURED_AT).toISOString());
  });
});

describe("the rendered cards", () => {
  it("an empty store answers with the empty note, not an empty page", () => {
    const { page } = mount();
    page.render([]);
    expect(cards()).toHaveLength(0);
    expect(document.querySelector("#reader-list")!.textContent).toBe(COPY.readerEmpty);
  });

  it("one card per draft with names, sequence, capture time and text", () => {
    const { page } = mount();
    page.render([draft()]);
    const [card] = cards();
    expect(card).toBeDefined();
    expect(card!.querySelector(".draft__book")!.textContent).toBe("Das Buch");
    expect(card!.querySelector(".draft__scene")!.textContent).toBe("Die Szene");
    expect(card!.querySelector(".draft__seq")!.textContent).toBe("#3");
    expect(card!.querySelector(".draft__when")!.textContent).toBe(formatWhen(CAPTURED_AT, "de"));
    expect(card!.querySelector("pre.draft__text")!.textContent).toBe("Prosa des Entwurfs");
    expect(card!.querySelector("pre")!.getAttribute("aria-label")).toBe(COPY.read);
    expect(buttonOf(card!, ".draft__discard").textContent).toBe(COPY.discard);
  });

  it("a collapsed group carries the group note and the group discard on one card", () => {
    const { page } = mount();
    page.render([draft({ sessionId: "w1" }), draft({ sessionId: "w2" })]);
    expect(cards()).toHaveLength(1);
    const card = cards()[0]!;
    expect(card.querySelector(".draft__sessions")!.textContent).toBe(COPY.groupNote + " (2)");
    expect(buttonOf(card, ".draft__discard").textContent).toBe(COPY.discardGroup);
  });
});

describe("the card's doors", () => {
  it("the read button moves the focus to the manuscript text", async () => {
    const { page } = mount();
    page.render([draft()]);
    buttonOf(cards()[0]!, ".draft__actions button").click();
    await vi.waitFor(() => expect(document.activeElement).toBe(cards()[0]!.querySelector("pre")));
  });

  it("the export button hands out the exact UTF-8 bytes under the stored name", async () => {
    vi.useFakeTimers();
    const text = "Prosa mit Umlauten äöüß und einem Emoji 🙂";
    const { page } = mount();
    page.render([draft({ text })]);
    const handed: Blob[] = [];
    const downloads: string[] = [];
    const realClick = HTMLAnchorElement.prototype.click;
    HTMLAnchorElement.prototype.click = function click(this: HTMLAnchorElement) {
      downloads.push(this.download);
      realClick.call(this);
    };
    URL.createObjectURL = (blob: Blob) => {
      handed.push(blob);
      return "blob:reader-test";
    };
    URL.revokeObjectURL = vi.fn();
    try {
      // jsdom has neither URL helper — the assignments above are the test's
      // own; the click spy restores the prototype's real click.
      buttonOf(cards()[0]!, ".draft__actions button:nth-child(2)").click();
      expect(handed).toHaveLength(1);
      expect(handed[0]!.type).toBe("text/plain;charset=utf-8");
      expect(await handed[0]!.text()).toBe(text);
      expect(handed[0]!.size).toBe(new TextEncoder().encode(text).length);
      expect(downloads).toEqual(["entwurf-s1.txt"]);
      vi.advanceTimersByTime(500);
      expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:reader-test");
    } finally {
      HTMLAnchorElement.prototype.click = realClick;
      delete (URL as unknown as Record<string, unknown>).createObjectURL;
      delete (URL as unknown as Record<string, unknown>).revokeObjectURL;
      vi.useRealTimers();
    }
  });
});

describe("the discard doors", () => {
  it("a landed discard removes the card and names the empty list", async () => {
    const { page, store } = mount();
    const row = draft();
    page.render([row]);
    buttonOf(cards()[0]!, ".draft__discard").click();
    await vi.waitFor(() => expect(store.discardDraftGroup).toHaveBeenCalledWith([row]));
    await vi.waitFor(() => expect(cards()).toHaveLength(0));
    expect(document.querySelector("#reader-list")!.textContent).toBe(COPY.readerEmpty);
    expect(document.activeElement).toBe(document.querySelector("#reader-heading"));
  });

  it("focus moves to the next card's text after a landed discard", async () => {
    const { page, store } = mount();
    const keep = draft({ sceneId: "s2", text: "Bleibt", capturedAt: CAPTURED_AT + 1 });
    page.render([draft(), keep]);
    buttonOf(cards()[1]!, ".draft__discard").click();
    await vi.waitFor(() => expect(store.discardDraftGroup).toHaveBeenCalledTimes(1));
    await vi.waitFor(() => expect(cards()).toHaveLength(1));
    expect(document.activeElement).toBe(cards()[0]!.querySelector("pre"));
  });

  it("a refusal over an already-removed selection names the removal, not a failure", async () => {
    const { page } = mount({
      store: { discardDraftGroup: vi.fn(async () => false) },
    });
    page.render([draft()]);
    buttonOf(cards()[0]!, ".draft__discard").click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.alreadyRemoved, tone: "warning" }));
    // The cards re-render from the store's truth: the removal already happened.
    expect(document.querySelector("#reader-list")!.textContent).toBe(COPY.readerEmpty);
  });

  it("a refusal with the draft still stored names the failure and keeps the card", async () => {
    const { page } = mount({
      store: {
        discardDraftGroup: vi.fn(async () => false),
        listDrafts: vi.fn(async () => [draft()]),
      },
    });
    page.render([draft()]);
    buttonOf(cards()[0]!, ".draft__discard").click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.discardFailed, tone: "error" }));
    expect(cards()).toHaveLength(1);
    await vi.waitFor(() => expect(buttonOf(cards()[0]!, ".draft__discard").disabled).toBe(false));
  });

  it("a thrown store error names the failure and re-arms the button", async () => {
    const { page } = mount({
      store: {
        discardDraftGroup: vi.fn(async () => {
          throw new Error("storage");
        }),
      },
    });
    page.render([draft()]);
    buttonOf(cards()[0]!, ".draft__discard").click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.discardFailed, tone: "error" }));
    await vi.waitFor(() => expect(buttonOf(cards()[0]!, ".draft__discard").disabled).toBe(false));
  });
});

describe("the compare decisions", () => {
  const sceneUrl = "/api/writing/scenes/s1";
  const chapterUrl = "/api/writing/chapters/ch1";
  const novelUrl = "/api/writing/novels/n1";
  const compareButton = () => buttonOf(cards()[0]!, ".draft__actions button:last-child");

  /** The context the server holds now for a live scene: the chapter names
   *  its current novel, the novel carries its name. A test overrides either
   *  answer through the handler's branch. */
  function serveScene(
    handler: (url: string) => unknown,
    options: { chapter?: Record<string, unknown>; novel?: Record<string, unknown> } = {},
  ) {
    return serve((url) => {
      if (url === chapterUrl) return okJson(options.chapter ?? { novel_id: "n1" });
      if (url === novelUrl) return okJson(options.novel ?? { title: "Das Buch" });
      return handler(url);
    });
  }

  beforeEach(() => {
    vi.stubGlobal("navigator", { onLine: true });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("identical text answers same — nothing to apply, both sides shown", async () => {
    const { page } = mount();
    page.render([draft()]);
    const fetched: string[] = [];
    serveScene((url) => {
      fetched.push(url);
      return okJson({ body: "Prosa des Entwurfs", body_version: "v7", title: "Neu benannt", chapter_id: "ch1" });
    });
    compareButton().click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.sameText, tone: "warning" }));
    // The compare establishes the scene and its current book before any apply.
    expect(fetched).toEqual([sceneUrl]);
    const diff = cards()[0]!.querySelector(".draft__diff") as HTMLElement;
    expect(diff.hidden).toBe(false);
    expect(diff.querySelectorAll("pre")[0]!.textContent).toBe("Prosa des Entwurfs");
    expect(diff.querySelectorAll("pre")[1]!.textContent).toBe("Prosa des Entwurfs");
    expect(diff.querySelector(".draft__sideTitle")!.textContent).toBe(COPY.currentVersion);
    // The card takes the name the server holds now.
    expect(cards()[0]!.querySelector(".draft__scene")!.textContent).toBe("Neu benannt");
    expect(diff.querySelector(".draft__apply")).toBeNull();
  });

  it("a renamed book and scene take the server's current names before the apply is offered", async () => {
    const { page } = mount();
    page.render([draft()]);
    serveScene(
      (url) => {
        expect(url).toBe(sceneUrl);
        return okJson({ body: "Neuere Prosa", body_version: "v7", title: "Der neue Szenentitel", chapter_id: "ch1" });
      },
      { novel: { title: "Umbenanntes Buch" } },
    );
    compareButton().click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.differs, tone: "warning" }));
    // The card shows the current book and scene the server named — never
    // the draft's remembered titles.
    expect(cards()[0]!.querySelector(".draft__book")!.textContent).toBe("Umbenanntes Buch");
    expect(cards()[0]!.querySelector(".draft__scene")!.textContent).toBe("Der neue Szenentitel");
    expect(cards()[0]!.querySelector(".draft__apply")).not.toBeNull();
  });

  it("an unreadable book context makes the comparison impossible — no apply, draft kept", async () => {
    const { page } = mount();
    page.render([draft()]);
    serveScene((url) => {
      expect(url).toBe(sceneUrl);
      return okJson({ body: "Neuere Prosa", body_version: "v7", title: "Die Szene", chapter_id: "ch1" });
    }, { novel: {} });
    // A chapter whose novel read answers 500: no apply door is offered.
    serve((url) => {
      if (url === chapterUrl) return okJson({ novel_id: "n1" });
      if (url === novelUrl) return status(500);
      return okJson({ body: "Neuere Prosa", body_version: "v7", title: "Die Szene", chapter_id: "ch1" });
    });
    compareButton().click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.compareFailed, tone: "error" }));
    expect(cards()).toHaveLength(1);
    expect(cards()[0]!.querySelector(".draft__apply")).toBeNull();
    expect((cards()[0]!.querySelector(".draft__diff") as HTMLElement).hidden).toBe(true);
  });

  it("a chapter that names no novel is the same impossible comparison", async () => {
    const { page } = mount();
    page.render([draft()]);
    serve((url) => {
      if (url === sceneUrl) return okJson({ body: "Neuere Prosa", body_version: "v7", chapter_id: "ch1" });
      return okJson({});
    });
    compareButton().click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.compareFailed, tone: "error" }));
    expect(cards()[0]!.querySelector(".draft__apply")).toBeNull();
  });

  it("a different server body offers the apply door under the differing note", async () => {
    const { page } = mount();
    page.render([draft()]);
    serveScene(() => okJson({ body: "Neuere Prosa", body_version: "v7", chapter_id: "ch1" }));
    compareButton().click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.differs, tone: "warning" }));
    expect(cards()[0]!.querySelector(".draft__apply")).not.toBeNull();
    const sides = [...cards()[0]!.querySelectorAll(".draft__sideTitle")];
    expect(sides.map((side) => side.textContent)).toEqual([COPY.currentVersion, COPY.draftVersion]);
  });

  it("a repeated comparison refused at the book read clears the previous comparison and Apply door", async () => {
    const { page } = mount();
    page.render([draft()]);
    serveScene(() => okJson({ body: "Neuere Prosa", body_version: "v7", chapter_id: "ch1" }));
    compareButton().click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.differs, tone: "warning" }));
    expect(cards()[0]!.querySelector(".draft__apply")).not.toBeNull();
    expect((cards()[0]!.querySelector(".draft__diff") as HTMLElement).hidden).toBe(false);
    // The repeat's book context read refuses: the old comparison and its
    // Apply door are gone, never left clickable under the failure note.
    serve((url) => {
      if (url === chapterUrl) return okJson({ novel_id: "n1" });
      if (url === novelUrl) return status(500);
      return okJson({ body: "Neuere Prosa", body_version: "v7", chapter_id: "ch1" });
    });
    compareButton().click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.compareFailed, tone: "error" }));
    expect(cards()[0]!.querySelector(".draft__apply")).toBeNull();
    const diff = cards()[0]!.querySelector(".draft__diff") as HTMLElement;
    expect(diff.hidden).toBe(true);
    expect(diff.querySelectorAll("pre")).toHaveLength(0);
    expect(cards()).toHaveLength(1);
  });

  it("a repeated comparison refused at the chapter read clears the previous comparison and Apply door", async () => {
    const { page } = mount();
    page.render([draft()]);
    serveScene(() => okJson({ body: "Neuere Prosa", body_version: "v7", chapter_id: "ch1" }));
    compareButton().click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.differs, tone: "warning" }));
    expect(cards()[0]!.querySelector(".draft__apply")).not.toBeNull();
    // The chapter read refuses: no Apply door survives from the first pass.
    serve((url) => {
      if (url === chapterUrl) return status(500);
      return okJson({ body: "Neuere Prosa", body_version: "v7", chapter_id: "ch1" });
    });
    compareButton().click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.compareFailed, tone: "error" }));
    expect(cards()[0]!.querySelector(".draft__apply")).toBeNull();
    expect((cards()[0]!.querySelector(".draft__diff") as HTMLElement).hidden).toBe(true);
    expect(cards()).toHaveLength(1);
  });

  it("a deleted scene on a live book is named and the draft is kept", async () => {
    const { page } = mount();
    page.render([draft()]);
    serve((url) => (url === sceneUrl ? status(404) : { ok: true, status: 200 }));
    compareButton().click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.sceneDeleted, tone: "warning" }));
    // No diff, no apply: the scene is gone on the server.
    expect((cards()[0]!.querySelector(".draft__diff") as HTMLElement).hidden).toBe(true);
  });

  it("a deleted book is named — no silent recreation", async () => {
    const { page } = mount();
    page.render([draft()]);
    serve(() => status(404));
    compareButton().click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.bookDeleted, tone: "error" }));
  });

  it("a deleted book behind the scene's chapter is named", async () => {
    const { page } = mount();
    page.render([draft()]);
    serve((url) => {
      if (url === sceneUrl) return okJson({ body: "Neuere Prosa", body_version: "v7", chapter_id: "ch1" });
      if (url === chapterUrl) return status(404);
      return okJson({ title: "Das Buch" });
    });
    compareButton().click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.bookDeleted, tone: "error" }));
    expect(cards()[0]!.querySelector(".draft__apply")).toBeNull();
  });

  it("a refusal during the book check names the impossible comparison — never a maybe", async () => {
    const { page } = mount();
    page.render([draft()]);
    serve((url) => {
      if (url === sceneUrl) return status(404);
      throw new Error("down");
    });
    compareButton().click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.compareFailed, tone: "error" }));
  });

  it("an outage answers the offline note when the reader knows it is offline", async () => {
    const { page } = mount();
    page.render([draft()]);
    vi.stubGlobal("navigator", { onLine: false });
    serve(() => {
      throw new Error("down");
    });
    compareButton().click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.offlineNote, tone: "warning" }));
  });

  it("a server refusal answers the impossible comparison when the reader is online", async () => {
    const { page } = mount();
    page.render([draft()]);
    serve(() => status(500));
    compareButton().click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.compareFailed, tone: "error" }));
  });
});

describe("the guarded apply", () => {
  const recoveryUrl = "/api/writing/scenes/s1/recovery-apply";
  const chapterUrl = "/api/writing/chapters/ch1";
  const novelUrl = "/api/writing/novels/n1";
  const freshSelection = () =>
    vi.fn(async () => ({
      drafts: { w1: { sequence: 3, text: "Prosa des Entwurfs" } },
      writers: { w1: { watermark: 3 } },
    }));
  const compareAndOfferApply = () => {
    buttonOf(cards()[0]!, ".draft__actions button:last-child").click();
    return vi.waitFor(() => expect(shown().text).toBe(COPY.differs));
  };
  type CallInit = { method?: string; body?: string };

  /** The conflict page the apply runs from: the compare answered a different
   *  server body and its book context, the recovery-apply lands where the
   *  test says, the bytes are counted. Only a POST is the apply — the reads
   *  are the compare's own GETs. */
  /** The selection double's answer type is the store's shape; the mock's
   *  literals stay loose — the factory reads only the fields it names. */
  type SelectionDouble = (sessionIds: readonly string[]) => Promise<unknown>;
  async function applyPage(overrides: {
    io?: SelectionDouble;
    pendingEdit?: () => Promise<boolean>;
    store?: Record<string, unknown>;
    scene?: Record<string, unknown>;
    putAnswer?: { ok: boolean; status: number };
    putThrows?: boolean;
  } = {}) {
    const harness = mount({
      io: {
        readSelection: overrides.io ?? freshSelection(),
        ...(overrides.pendingEdit ? { readPendingEdit: overrides.pendingEdit } : {}),
      },
      ...(overrides.store ? { store: overrides.store } : {}),
    });
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: CallInit) => {
      if (init?.method === "POST") {
        harness.putCalls.push({ url, body: JSON.parse(init.body!) });
        if (overrides.putThrows) throw new Error("down");
        return overrides.putAnswer ?? { ok: true, status: 200 };
      }
      if (url === chapterUrl) return okJson({ novel_id: "n1" });
      if (url === novelUrl) return okJson({ title: "Das Buch" });
      return okJson({ chapter_id: "ch1", ...(overrides.scene ?? { body: "Neuere Prosa", body_version: "v7" }) });
    }));
    harness.page.render([draft()]);
    await compareAndOfferApply();
    return harness;
  }

  beforeEach(() => {
    vi.stubGlobal("navigator", { onLine: true });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("an unchanged selection sends the recovery apply with the served version, then retires the group", async () => {
    const { putCalls, store } = await applyPage();
    const row = draft();
    buttonOf(cards()[0]!, ".draft__apply").click();
    await vi.waitFor(() => expect(store.discardDraftGroup).toHaveBeenCalledWith([row]));
    expect(putCalls).toEqual([
      {
        url: recoveryUrl,
        body: { body: "Prosa des Entwurfs", expected_version: "v7" },
      },
    ]);
    await vi.waitFor(() => expect(cards()).toHaveLength(0));
    expect(document.querySelector("#reader-list")!.textContent).toBe(COPY.readerEmpty);
    expect(document.activeElement).toBe(document.querySelector("#reader-heading"));
  });

  it("a server without a version sends the draft body alone — the new route, never the ordinary PUT", async () => {
    const { putCalls } = await applyPage({ scene: { body: "Neuere Prosa", chapter_id: "ch1" } });
    buttonOf(cards()[0]!, ".draft__apply").click();
    await vi.waitFor(() => expect(putCalls).toHaveLength(1));
    expect(putCalls[0]!.url).toBe(recoveryUrl);
    expect(putCalls[0]!.body).toEqual({ body: "Prosa des Entwurfs" });
  });

  it("an old server without the recovery route (404) keeps the draft and names the refusal", async () => {
    const { store, putCalls } = await applyPage({ putAnswer: { ok: false, status: 404 } });
    buttonOf(cards()[0]!, ".draft__apply").click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.applyFailed, tone: "error" }));
    // The request went to the new route only; nothing was retired.
    expect(putCalls).toHaveLength(1);
    expect(putCalls[0]!.url).toBe(recoveryUrl);
    expect(store.discardDraftGroup).not.toHaveBeenCalled();
    expect(cards()).toHaveLength(1);
    await vi.waitFor(() => expect(buttonOf(cards()[0]!, ".draft__apply").disabled).toBe(false));
  });

  it("a draft that moved between compare and apply refuses, re-renders the store's truth and needs a fresh compare", async () => {
    const moved = draft({ sequence: 4, text: "Andere Prosa" });
    const { putCalls } = await applyPage({
      io: async () => ({
        drafts: { w1: { sequence: 4, text: "Andere Prosa" } },
        writers: { w1: { watermark: 4 } },
      }),
      store: { listDrafts: vi.fn(async () => [moved]) },
    });
    buttonOf(cards()[0]!, ".draft__apply").click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.drift, tone: "error" }));
    expect(putCalls).toEqual([]);
    // The stale card/group was replaced by the store's truth: no diff, no
    // apply door — a fresh comparison is required before applying.
    expect(cards()).toHaveLength(1);
    expect(cards()[0]!.querySelector("pre.draft__text")!.textContent).toBe("Andere Prosa");
    expect(cards()[0]!.querySelector(".draft__apply")).toBeNull();
    expect((cards()[0]!.querySelector(".draft__diff") as HTMLElement).hidden).toBe(true);
    // Focus lands on the refreshed selection, never stranded on the removed door.
    expect(document.activeElement).toBe(cards()[0]!.querySelector("pre"));
  });

  it("a failing store read after drift names the storage and keeps the draft exportable", async () => {
    const { putCalls } = await applyPage({
      io: async () => ({
        drafts: { w1: { sequence: 4, text: "Andere Prosa" } },
        writers: { w1: { watermark: 4 } },
      }),
      store: {
        listDrafts: vi.fn(async () => {
          throw new Error("storage");
        }),
      },
    });
    buttonOf(cards()[0]!, ".draft__apply").click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.driftRefreshFailed, tone: "warning" }));
    expect(putCalls).toEqual([]);
    // The card stays as it was, its export door still there, the apply
    // re-armed rather than left disabled.
    expect(cards()).toHaveLength(1);
    expect(cards()[0]!.querySelector(".draft__actions button:nth-child(2)")).not.toBeNull();
    await vi.waitFor(() => expect(buttonOf(cards()[0]!, ".draft__apply").disabled).toBe(false));
  });

  it("a selection read that fails refuses the apply the same way", async () => {
    const { putCalls } = await applyPage({
      io: async () => {
        throw new Error("storage");
      },
    });
    buttonOf(cards()[0]!, ".draft__apply").click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.drift, tone: "error" }));
    expect(putCalls).toEqual([]);
  });

  it("a live editor holding a pending unsaved edit refuses the apply before any request", async () => {
    const { store, putCalls } = await applyPage({ pendingEdit: vi.fn(async () => true) });
    buttonOf(cards()[0]!, ".draft__apply").click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.pendingEdit, tone: "warning" }));
    expect(putCalls).toEqual([]);
    expect(store.discardDraftGroup).not.toHaveBeenCalled();
    expect(cards()).toHaveLength(1);
    await vi.waitFor(() => expect(buttonOf(cards()[0]!, ".draft__apply").disabled).toBe(false));
  });

  it("a pending-edit check that cannot be established refuses the same way", async () => {
    const { putCalls } = await applyPage({
      pendingEdit: vi.fn(async () => {
        throw new Error("locks unavailable");
      }),
    });
    buttonOf(cards()[0]!, ".draft__apply").click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.pendingEdit, tone: "warning" }));
    expect(putCalls).toEqual([]);
  });

  it("a refused recovery apply keeps the draft and names the refusal", async () => {
    const { store } = await applyPage({ putAnswer: { ok: false, status: 409 } });
    buttonOf(cards()[0]!, ".draft__apply").click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.applyFailed, tone: "error" }));
    expect(store.discardDraftGroup).not.toHaveBeenCalled();
    await vi.waitFor(() => expect(buttonOf(cards()[0]!, ".draft__apply").disabled).toBe(false));
  });

  it("a landed apply whose cleanup refuses names the state and re-renders the store's truth", async () => {
    const { store } = await applyPage({
      store: {
        discardDraftGroup: vi.fn(async () => false),
        listDrafts: vi.fn(async () => [draft({ sessionId: "w1" })]),
      },
    });
    buttonOf(cards()[0]!, ".draft__apply").click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.cleanupFailed, tone: "error" }));
    // The refreshed card is reviewable again — the retry door is its discard.
    expect(cards()).toHaveLength(1);
    expect(store.discardDraftGroup).toHaveBeenCalledTimes(1);
  });

  it("a landing apply whose cleanup throws still names the cleanup when the refresh works", async () => {
    const { store } = await applyPage({
      store: {
        discardDraftGroup: vi.fn(async () => {
          throw new Error("storage");
        }),
        listDrafts: vi.fn(async () => [draft({ sessionId: "w1" })]),
      },
    });
    buttonOf(cards()[0]!, ".draft__apply").click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.cleanupFailed, tone: "error" }));
    expect(cards()).toHaveLength(1);
    expect(store.discardDraftGroup).toHaveBeenCalledTimes(1);
  });

  it("a put that throws keeps the draft and names the refusal", async () => {
    const { store } = await applyPage({ putThrows: true });
    buttonOf(cards()[0]!, ".draft__apply").click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.applyFailed, tone: "error" }));
    expect(store.discardDraftGroup).not.toHaveBeenCalled();
    await vi.waitFor(() => expect(buttonOf(cards()[0]!, ".draft__apply").disabled).toBe(false));
  });

  it("a landed apply whose cleanup and refresh both fail names the failed refresh, never claiming current cards", async () => {
    const { store } = await applyPage({
      store: {
        discardDraftGroup: vi.fn(async () => {
          throw new Error("storage");
        }),
        listDrafts: vi.fn(async () => {
          throw new Error("storage");
        }),
      },
    });
    buttonOf(cards()[0]!, ".draft__apply").click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.cleanupRefreshFailed, tone: "error" }));
    // The failed refresh leaves the card as it was; focus still lands on it.
    expect(cards()).toHaveLength(1);
    await vi.waitFor(() => expect(document.activeElement).toBe(cards()[0]!.querySelector("pre")));
    expect(store.discardDraftGroup).toHaveBeenCalledTimes(1);
  });

  it("a landed apply over an already-removed selection names the removal", async () => {
    const { store } = await applyPage({
      store: {
        discardDraftGroup: vi.fn(async () => false),
        listDrafts: vi.fn(async () => []),
      },
    });
    buttonOf(cards()[0]!, ".draft__apply").click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.alreadyRemoved, tone: "warning" }));
    expect(document.querySelector("#reader-list")!.textContent).toBe(COPY.readerEmpty);
    void store;
  });
});

describe("selectionAlreadyGone — the store's truth for a refused cleanup", () => {
  it("is true only when every selected session is gone from the store", async () => {
    const { page } = mount({
      store: { listDrafts: vi.fn(async () => [draft({ sessionId: "w2" })]) },
    });
    await expect(page.selectionAlreadyGone([draft({ sessionId: "w1" })])).resolves.toBe(true);
    await expect(page.selectionAlreadyGone([draft({ sessionId: "w2" })])).resolves.toBe(false);
  });
});

describe("a confirmed purge reaches the other open readers", () => {
  it("another reader's confirmed purge re-reads the store and re-renders this reader empty", async () => {
    let purgeHandler: (() => void) | undefined;
    const listDrafts = vi.fn(async () => [draft()]);
    const { page } = mount({
      io: { onPurge: (handle: () => void) => { purgeHandler = handle; return () => {}; } },
      store: { listDrafts },
    });
    expect(purgeHandler).toBeDefined();
    page.render([draft()]);
    expect(cards()).toHaveLength(1);
    // The other reader confirmed the profile purge: this reader's cards go.
    listDrafts.mockResolvedValueOnce([]);
    purgeHandler!();
    await vi.waitFor(() => expect(cards()).toHaveLength(0));
    expect(listDrafts).toHaveBeenCalledTimes(1);
    expect(document.querySelector("#reader-list")!.textContent).toBe(COPY.readerEmpty);
  });

  it("a failing re-read after the purge clears the purged cards and names the storage", async () => {
    let purgeHandler: (() => void) | undefined;
    const listDrafts = vi.fn(async (): Promise<RecoveryRow[]> => {
      throw new Error("storage");
    });
    const { page } = mount({
      io: { onPurge: (handle: () => void) => { purgeHandler = handle; return () => {}; } },
      store: { listDrafts },
    });
    page.render([draft()]);
    expect(cards()).toHaveLength(1);
    purgeHandler!();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.storageBlocked, tone: "error" }));
    // The purged text is neither shown nor exportable here.
    expect(cards()).toHaveLength(0);
    expect(document.querySelector("#reader-list")!.textContent).not.toContain("Prosa des Entwurfs");
  });
});

describe("the protection switch", () => {
  function mountedSwitch(enabled = true, io?: Record<string, unknown>) {
    const harness = mount(io ? { io } : {});
    const mounted = harness.page.protectionSwitch(enabled);
    document.querySelector("main.reader")!.append(mounted.label);
    document.body.append(mounted.dialog);
    const input = mounted.label.querySelector("input") as HTMLInputElement;
    return { ...harness, input, dialog: mounted.dialog, label: mounted.label };
  }

  it("switching off asks the question, hides the page behind it and focuses the keep door", () => {
    const { input, dialog, label } = mountedSwitch();
    expect(input.checked).toBe(true);
    input.checked = false;
    input.dispatchEvent(new Event("change"));
    expect(dialog.hidden).toBe(false);
    expect(label.parentElement!.inert).toBe(true);
    expect(document.activeElement).toBe(dialog.querySelector(".reader__cancel"));
    expect(dialog.querySelector(".reader__confirmTitle")!.textContent).toBe(COPY.disable);
    expect(dialog.querySelector(".reader__confirmBody")!.textContent).toBe(COPY.sharedDevice);
  });

  it("keeping re-arms the switch without touching the store", () => {
    const { input, dialog, store, label } = mountedSwitch();
    input.checked = false;
    input.dispatchEvent(new Event("change"));
    dialog.querySelector(".reader__cancel")!.dispatchEvent(new Event("click"));
    expect(dialog.hidden).toBe(true);
    expect(label.parentElement!.inert).toBe(false);
    expect(input.checked).toBe(true);
    expect(input.getAttribute("aria-checked")).toBe("true");
    expect(store.setDraftProtection).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(input);
  });

  it("Escape closes the question", () => {
    const { input, dialog } = mountedSwitch();
    input.checked = false;
    input.dispatchEvent(new Event("change"));
    dialog.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    expect(dialog.hidden).toBe(true);
    expect(input.checked).toBe(true);
  });

  it("Tab cycles the two doors of the dialog", () => {
    const { input, dialog } = mountedSwitch();
    input.checked = false;
    input.dispatchEvent(new Event("change"));
    const cancel = dialog.querySelector(".reader__cancel") as HTMLButtonElement;
    const confirm = dialog.querySelector(".reader__confirmBtn") as HTMLButtonElement;
    dialog.dispatchEvent(new KeyboardEvent("keydown", { key: "Tab", bubbles: true }));
    expect(document.activeElement).toBe(confirm);
    dialog.dispatchEvent(new KeyboardEvent("keydown", { key: "Tab", shiftKey: true, bubbles: true }));
    expect(document.activeElement).toBe(cancel);
  });

  it("confirming purges this profile through the store's confirmed disable", async () => {
    const { input, dialog, store, announcePolicyChange } = mountedSwitch();
    input.checked = false;
    input.dispatchEvent(new Event("change"));
    (dialog.querySelector(".reader__confirmBtn") as HTMLButtonElement).click();
    await vi.waitFor(() => expect(store.setDraftProtection).toHaveBeenCalledWith(false));
    // The note stays as it is; the list answers the empty store.
    expect(note().hidden).toBe(true);
    expect(document.querySelector("#reader-list")!.textContent).toBe(COPY.readerEmpty);
    expect(announcePolicyChange).toHaveBeenCalledTimes(1);
    expect(dialog.hidden).toBe(true);
    expect(input.checked).toBe(false);
    expect(document.activeElement).toBe(document.querySelector("#reader-heading"));
  });

  it("confirming the purge announces it to the other open readers; a refused purge does not", async () => {
    const announcePurge = vi.fn();
    const { input, dialog, store } = mountedSwitch(true, { announcePurge });
    input.checked = false;
    input.dispatchEvent(new Event("change"));
    (dialog.querySelector(".reader__confirmBtn") as HTMLButtonElement).click();
    await vi.waitFor(() => expect(store.setDraftProtection).toHaveBeenCalledWith(false));
    await vi.waitFor(() => expect(announcePurge).toHaveBeenCalledTimes(1));
  });

  it("a refused purge announces nothing to the other readers", async () => {
    const announcePurge = vi.fn();
    const { input, dialog, store } = mountedSwitch(true, { announcePurge });
    (store.setDraftProtection as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("storage"));
    input.checked = false;
    input.dispatchEvent(new Event("change"));
    (dialog.querySelector(".reader__confirmBtn") as HTMLButtonElement).click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.purgeFailed, tone: "error" }));
    expect(announcePurge).not.toHaveBeenCalled();
  });

  it("a refused purge names the failure and keeps the switch on", async () => {
    const { input, dialog, store } = mountedSwitch();
    (store.setDraftProtection as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("storage"));
    input.checked = false;
    input.dispatchEvent(new Event("change"));
    (dialog.querySelector(".reader__confirmBtn") as HTMLButtonElement).click();
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.purgeFailed, tone: "error" }));
    expect(input.checked).toBe(true);
    expect(dialog.hidden).toBe(false);
  });

  it("switching on is the switch's own door: a fresh epoch, then the editors follow", async () => {
    const { input, store, announcePolicyChange } = mountedSwitch(false);
    input.checked = true;
    input.dispatchEvent(new Event("change"));
    await vi.waitFor(() => expect(store.setDraftProtection).toHaveBeenCalledWith(true));
    await vi.waitFor(() => expect(announcePolicyChange).toHaveBeenCalledTimes(1));
    expect(input.disabled).toBe(false);
    expect(input.getAttribute("aria-checked")).toBe("true");
  });

  it("a refused enable names the blocked storage and stays off", async () => {
    const { input, store } = mountedSwitch(false);
    (store.setDraftProtection as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("storage"));
    input.checked = true;
    input.dispatchEvent(new Event("change"));
    await vi.waitFor(() => expect(shown()).toEqual({ text: COPY.storageBlocked, tone: "error" }));
    expect(input.checked).toBe(false);
    expect(input.disabled).toBe(false);
    expect(input.getAttribute("aria-checked")).toBe("false");
  });
});
