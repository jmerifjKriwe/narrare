// @vitest-environment jsdom
/**
 * The timeline CRUD dialogs (W6 Task 3) — the planning capability's editing
 * layer on the modal discipline the house dialogs speak (`@shell/ui/
 * modalKeys`): the trap and the wrap shared, the Escape answer each
 * dialog's own (forms hold while dirty or busy, the destructive confirm
 * cancels unless busy), focus lands on the first answer and returns to
 * the opener on every close. The mutations fire the REAL client calls
 * (the client mocked at its module boundary, the house pattern); the
 * create POSTs the whole writer-facing row, the edit PUTs ONLY the
 * dirtied fields — the client's mirror of the server's `model_fields_set`
 * contract, a carried null clearing the chapter link or the position —
 * and the delete confirms the named loss before it happens. A refusal
 * keeps the answers and names the loss-free error with a retry. The face
 * speaks du-tone in all three catalogs.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import type { Chapter, TimelineEvent } from "@shell/lib/api/client";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de } from "@shell/lib/test/catalogs";

import { CreateEventDialog, DeleteEventDialog, EditEventDialog } from "./timelineDialogs";

const api = apiMock();

configure({ asyncUtilTimeout: 5000 });

const NOVEL_ID = "11111111-1111-1111-1111-111111111111";
const CHAPTER_ID = "22222222-2222-2222-2222-222222222222";

function chapterRow(overrides: Partial<Chapter> & { id: string }): Chapter {
  return {
    novel_id: NOVEL_ID,
    title: "Nevada-Rückblende",
    position: 2,
    word_count: 0,
    created_at: "2026-11-18T10:00:00Z",
    updated_at: "2026-11-18T10:00:00Z",
    scene_count: 0,
    target_words: null,
    ...overrides,
  };
}

const CHAPTERS = [
  chapterRow({ id: CHAPTER_ID, title: "Ankunft", position: 0 }),
  chapterRow({ id: "33333333-3333-3333-3333-333333333333", title: "Notfall-Code", position: 1 }),
];

function eventRow(overrides: Partial<TimelineEvent> & { id: string }): TimelineEvent {
  return {
    novel_id: NOVEL_ID,
    chapter_id: CHAPTER_ID,
    title: "Unglück auf Station 7",
    description: "Verdampfung des Hauptlabors.",
    position: 2,
    date_label: "14. Nov 2284",
    character_names: ["Maya Chen", "Lin Chen"],
    created_at: "2026-11-18T10:00:00Z",
    updated_at: "2026-11-18T10:00:00Z",
    ...overrides,
  };
}

const EVENT = eventRow({ id: "44444444-4444-4444-4444-444444444444" });
const createBody = (title: string) => ({ title, description: "", date_label: "", character_names: [], chapter_id: null, position: null });

/** An opener button plus the dialog it opens; closing unmounts the dialog so
 *  the focus-return contract can be read off the opener. */
function harness(dialog: (close: () => void) => ReactNode, openerId = "opener") {
  return function Harness() {
    const [open, setOpen] = useState(false);
    return (
      <>
        <button id={openerId} type="button" onClick={() => setOpen(true)}>
          opener
        </button>
        {open && dialog(() => setOpen(false))}
      </>
    );
  };
}

function mount(Harness: () => ReactNode) {
  render(
    <QueryClientProvider client={queryClient}>
      <Harness />
    </QueryClientProvider>,
  );
}

function openDialog() {
  fireEvent.click(screen.getByText("opener"));
}

/** The labelled input the dialogs render, found by its label text. */
function field(label: string): HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement {
  const found = screen.getByLabelText(label);
  return found as HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;
}

beforeEach(() => {
  applyLocale("de");
  api.POST.mockImplementation((path: string) => {
    throw new Error(`unexpected unscripted POST: ${path}`);
  });
  api.PUT.mockImplementation((path: string) => {
    throw new Error(`unexpected unscripted PUT: ${path}`);
  });
  api.DELETE.mockImplementation((path: string) => {
    throw new Error(`unexpected unscripted DELETE: ${path}`);
  });
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.clearAllMocks();
  applyLocale(null);
});

describe("CreateEventDialog", () => {
  it("focuses the title and returns to the opener on close", () => {
    mount(harness((onClose) => (
      <CreateEventDialog novelId={NOVEL_ID} chapters={CHAPTERS} openerId="opener" onClose={onClose} />
    )));
    openDialog();
    const title = field(catalogText(de, "planning.crud.titleLabel"));
    expect(document.activeElement).toBe(title);
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "planning.crud.cancel") }));
    const opener = document.getElementById("opener");
    expect(opener).not.toBeNull();
    expect(document.activeElement).toBe(opener);
  });

  it("the scrim is a presentation layer, not a keyboard stop; a press outside closes and returns focus", () => {
    mount(harness((onClose) => (
      <CreateEventDialog novelId={NOVEL_ID} chapters={CHAPTERS} openerId="opener" onClose={onClose} />
    )));
    openDialog();
    const scrim = screen.getByTestId("modal-scrim-create-event");
    // The backdrop names itself as the presentational click-catcher it is:
    // it closes the dialog for the pointer and stays out of the tab ring.
    expect(scrim.getAttribute("role")).toBe("presentation");
    expect(scrim.hasAttribute("tabindex")).toBe(false);
    scrim.focus();
    expect(document.activeElement).not.toBe(scrim);

    fireEvent.mouseDown(scrim);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(screen.getByText("opener"));
  });

  it("refuses a blank title with its own words — the server never sees it", async () => {
    mount(harness((onClose) => (
      <CreateEventDialog novelId={NOVEL_ID} chapters={CHAPTERS} openerId="opener" onClose={onClose} />
    )));
    openDialog();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "planning.crud.save") }));
    const guard = await screen.findByRole("alert");
    expect(within(guard).getByText(catalogText(de, "planning.crud.titleRequired"))).toBeTruthy();
    expect(api.POST).not.toHaveBeenCalled();
  });

  it("POSTs the whole writer-facing row — chips as names, empty position as null", async () => {
    api.POST.mockImplementation(
      strictReply(reply.post("/api/planning/novels/{novel_id}/timeline-events", 201, EVENT), {
        params: { path: { novel_id: NOVEL_ID } },
        body: {
          title: "Empfang des Notfall-Signals",
          description: "Das Signal moduliert auf 14.2 Hz.",
          date_label: "Tag 03 (04:12 Uhr)",
          character_names: ["Maya Chen", "ARIA"],
          chapter_id: CHAPTER_ID,
          position: 7,
        },
      }),
    );
    mount(harness((onClose) => (
      <CreateEventDialog novelId={NOVEL_ID} chapters={CHAPTERS} openerId="opener" onClose={onClose} />
    )));
    openDialog();
    fireEvent.change(field(catalogText(de, "planning.crud.titleLabel")), { target: { value: "  Empfang des Notfall-Signals " } });
    fireEvent.change(field(catalogText(de, "planning.crud.dateLabel")), { target: { value: "Tag 03 (04:12 Uhr)" } });
    fireEvent.change(field(catalogText(de, "planning.crud.descriptionLabel")), {
      target: { value: "Das Signal moduliert auf 14.2 Hz." },
    });
    // The names box commits a chip on Enter, the draft's comma-separated way.
    const names = field(catalogText(de, "planning.crud.namesLabel")) as HTMLInputElement;
    fireEvent.change(names, { target: { value: "Maya Chen" } });
    fireEvent.keyDown(names, { key: "Enter" });
    fireEvent.change(names, { target: { value: "ARIA" } });
    fireEvent.keyDown(names, { key: "," });
    fireEvent.change(field(catalogText(de, "planning.crud.positionLabel")), { target: { value: "7" } });
    fireEvent.change(field(catalogText(de, "planning.crud.chapterLabel")), { target: { value: CHAPTER_ID } });

    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "planning.crud.save") }));
    await waitFor(() => expect(api.POST).toHaveBeenCalled());
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(201);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.POST).toHaveBeenCalledWith("/api/planning/novels/{novel_id}/timeline-events", {
      params: { path: { novel_id: NOVEL_ID } },
      body: {
        title: "Empfang des Notfall-Signals",
        description: "Das Signal moduliert auf 14.2 Hz.",
        date_label: "Tag 03 (04:12 Uhr)",
        character_names: ["Maya Chen", "ARIA"],
        chapter_id: CHAPTER_ID,
        position: 7,
      },
    });
  });

  it("a fractional position is refused with its own words — the wire never sees it", async () => {
    api.POST.mockImplementation(
      strictReply(reply.post("/api/planning/novels/{novel_id}/timeline-events", 201, EVENT), {
        params: { path: { novel_id: NOVEL_ID } },
        body: {
          title: "Verlegung Transmitter L2",
          description: "",
          date_label: "",
          character_names: [],
          chapter_id: null,
          position: 3,
        },
      }),
    );
    mount(harness((onClose) => (
      <CreateEventDialog novelId={NOVEL_ID} chapters={CHAPTERS} openerId="opener" onClose={onClose} />
    )));
    openDialog();
    fireEvent.change(field(catalogText(de, "planning.crud.titleLabel")), { target: { value: "Verlegung Transmitter L2" } });
    fireEvent.change(field(catalogText(de, "planning.crud.positionLabel")), { target: { value: "2.5" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "planning.crud.save") }));
    const guard = await screen.findByRole("alert");
    expect(within(guard).getByText(catalogText(de, "planning.crud.positionInteger"))).toBeTruthy();
    expect(api.POST).not.toHaveBeenCalled();

    // A whole number passes the guard and crosses the wire.
    fireEvent.change(field(catalogText(de, "planning.crud.positionLabel")), { target: { value: "3" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "planning.crud.save") }));
    await waitFor(() => expect(api.POST).toHaveBeenCalled());
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(201);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.POST.mock.calls[0]![1].body).toMatchObject({ position: 3 });
  });

  it("an empty position and chapter POST as the honest nulls", async () => {
    api.POST.mockImplementation(
      strictReply(reply.post("/api/planning/novels/{novel_id}/timeline-events", 201, EVENT), {
        params: { path: { novel_id: NOVEL_ID } },
        body: {
          title: "Öffnung von Sektor D-4",
          description: "",
          date_label: "",
          character_names: [],
          chapter_id: null,
          position: null,
        },
      }),
    );
    mount(harness((onClose) => (
      <CreateEventDialog novelId={NOVEL_ID} chapters={CHAPTERS} openerId="opener" onClose={onClose} />
    )));
    openDialog();
    fireEvent.change(field(catalogText(de, "planning.crud.titleLabel")), { target: { value: "Öffnung von Sektor D-4" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "planning.crud.save") }));
    await waitFor(() => expect(api.POST).toHaveBeenCalled());
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(201);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.POST.mock.calls[0]![1].body).toMatchObject({
      chapter_id: null,
      position: null,
      character_names: [],
    });
  });

  it("the save commits a pending name draft — a chip typed but not committed rides the payload", async () => {
    api.POST.mockImplementation(
      strictReply(reply.post("/api/planning/novels/{novel_id}/timeline-events", 201, EVENT), {
        params: { path: { novel_id: NOVEL_ID } },
        body: {
          title: "Notruf der Artemis",
          description: "",
          date_label: "",
          character_names: ["ARIA"],
          chapter_id: null,
          position: null,
        },
      }),
    );
    mount(harness((onClose) => (
      <CreateEventDialog novelId={NOVEL_ID} chapters={CHAPTERS} openerId="opener" onClose={onClose} />
    )));
    openDialog();
    fireEvent.change(field(catalogText(de, "planning.crud.titleLabel")), { target: { value: "Notruf der Artemis" } });
    const names = field(catalogText(de, "planning.crud.namesLabel")) as HTMLInputElement;
    fireEvent.change(names, { target: { value: "ARIA" } });
    // Straight to save — no Enter, no comma, no blur: the draft is an
    // answer in progress and must cross the wire with the row.
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "planning.crud.save") }));
    await waitFor(() => expect(api.POST).toHaveBeenCalled());
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(201);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.POST.mock.calls[0]![1].body).toMatchObject({ character_names: ["ARIA"] });
  });

  it("holds every close path while busy, then closes on the landing", async () => {
    let resolvePost!: (answer: ReturnType<typeof reply.post<"/api/planning/novels/{novel_id}/timeline-events", 201>>) => void;
    const answer = reply.post("/api/planning/novels/{novel_id}/timeline-events", 201, EVENT);
    const strict = strictReply(answer, {
      params: { path: { novel_id: NOVEL_ID } },
      body: { title: "Neues Ereignis" },
    });
    api.POST.mockImplementation((path: string, init?: unknown) => {
      strict(path, init);
      return new Promise<ReturnType<typeof reply.post<"/api/planning/novels/{novel_id}/timeline-events", 201>>>((resolve) => {
        resolvePost = resolve;
      });
    });
    mount(harness((onClose) => (
      <CreateEventDialog novelId={NOVEL_ID} chapters={CHAPTERS} openerId="opener" onClose={onClose} />
    )));
    openDialog();
    fireEvent.change(field(catalogText(de, "planning.crud.titleLabel")), { target: { value: "Neues Ereignis" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "planning.crud.save") }));
    const busy = await screen.findByRole("button", { name: catalogText(de, "planning.crud.busy") });
    expect(api.POST.mock.calls[0]![1].body).toEqual(createBody("Neues Ereignis"));
    expect((busy as HTMLButtonElement).disabled).toBe(true);
    expect(
      (screen.getByRole("button", { name: catalogText(de, "planning.crud.cancel") }) as HTMLButtonElement).disabled,
    ).toBe(true);
    // Escape holds too — the write is engaged — and says so (#1024).
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(screen.getByTestId("modal-hold").textContent).toBe(catalogText(de, "shell.modal.busyHold"));

    resolvePost(answer);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const settled = await (api.POST.mock.results[0]!.value as Promise<{ response: Response }>);
    expect(settled.response.status).toBe(201);
    expect(api.POST.mock.calls[0]![1].body).toEqual(createBody("Neues Ereignis"));
  });

  it("a refusal keeps the answers, names the error, and the retry re-fires the ask", async () => {
    const expected = {
      params: { path: { novel_id: NOVEL_ID } },
      body: { title: "Neues Ereignis" },
    };
    api.POST.mockImplementationOnce(
      strictReply(
        reply.post("/api/planning/novels/{novel_id}/timeline-events", 422, {
          detail: "unknown chapter id: x",
        }),
        expected,
      ),
    ).mockImplementationOnce(
      strictReply(reply.post("/api/planning/novels/{novel_id}/timeline-events", 201, EVENT), expected),
    );
    mount(harness((onClose) => (
      <CreateEventDialog novelId={NOVEL_ID} chapters={CHAPTERS} openerId="opener" onClose={onClose} />
    )));
    openDialog();
    fireEvent.change(field(catalogText(de, "planning.crud.titleLabel")), { target: { value: "Neues Ereignis" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "planning.crud.save") }));
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "planning.crud.error"))).toBeTruthy();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(422);
    expect(api.POST.mock.calls[0]![1].body).toEqual(createBody("Neues Ereignis"));
    // The answers stay on the fields.
    expect((field(catalogText(de, "planning.crud.titleLabel")) as HTMLInputElement).value).toBe("Neues Ereignis");

    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "planning.crud.retry") }));
    await waitFor(() => expect(api.POST).toHaveBeenCalledTimes(2));
    expect(api.POST.mock.results[1]?.type).toBe("return");
    expect((api.POST.mock.results[1]!.value as { response: Response }).response.status).toBe(201);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.POST.mock.calls[1]![1].body).toEqual(createBody("Neues Ereignis"));
  });

  it("pristine closes on Escape; a typed change holds the silent paths", () => {
    mount(harness((onClose) => (
      <CreateEventDialog novelId={NOVEL_ID} chapters={CHAPTERS} openerId="opener" onClose={onClose} />
    )));
    openDialog();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();

    // The first harness leaves before the second stands — one opener at a
    // time, or the text queries cannot tell them apart.
    cleanup();
    mount(harness((onClose) => (
      <CreateEventDialog novelId={NOVEL_ID} chapters={CHAPTERS} openerId="opener-2" onClose={onClose} />
    )));
    fireEvent.click(screen.getByText("opener"));
    fireEvent.change(field(catalogText(de, "planning.crud.titleLabel")), { target: { value: "x" } });
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(screen.getByTestId("modal-hold").textContent).toBe(catalogText(de, "shell.modal.dirtyHold"));
  });

  it("a typed-but-uncommitted name holds every silent close path", () => {
    mount(harness((onClose) => (
      <CreateEventDialog novelId={NOVEL_ID} chapters={CHAPTERS} openerId="opener" onClose={onClose} />
    )));
    openDialog();
    const names = field(catalogText(de, "planning.crud.namesLabel")) as HTMLInputElement;
    fireEvent.change(names, { target: { value: "ARIA" } });
    // The draft is an answer in progress, not nothing: Escape holds, the
    // cross dims, the scrim holds the same line.
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(
      (screen.getByRole("button", { name: catalogText(de, "planning.crud.close") }) as HTMLButtonElement).disabled,
    ).toBe(true);
    fireEvent.mouseDown(screen.getByTestId("modal-scrim-create-event"));
    expect(screen.getByRole("dialog")).toBeTruthy();
    // Committing the chip keeps the hold — now as a real name change.
    fireEvent.keyDown(names, { key: "Enter" });
    expect(screen.getByText("ARIA")).toBeTruthy();
    expect(screen.getByRole("dialog")).toBeTruthy();
  });
});

describe("the modal viewport", () => {
  it("the panels keep to a short viewport — long content scrolls inside the frame", () => {
    mount(harness((onClose) => (
      <CreateEventDialog novelId={NOVEL_ID} chapters={CHAPTERS} openerId="opener" onClose={onClose} />
    )));
    openDialog();
    const panel = screen.getByRole("dialog");
    // The writing family's NewBookDialog answer: the panel never outgrows
    // the scrim's box (100vh minus its p-4) and scrolls its own overflow.
    expect(panel.className).toContain("max-h-[calc(100vh-2rem)]");
    expect(panel.className).toContain("overflow-y-auto");

    cleanup();
    mount(harness((onClose) => (
      <DeleteEventDialog event={EVENT} novelId={NOVEL_ID} openerId="opener" onCancel={onClose} onDeleted={onClose} />
    )));
    fireEvent.click(screen.getByText("opener"));
    const confirm = screen.getByRole("alertdialog");
    expect(confirm.className).toContain("max-h-[calc(100vh-2rem)]");
    expect(confirm.className).toContain("overflow-y-auto");
  });
});

describe("EditEventDialog", () => {
  it("prefills every field from the row and PUTs nothing until dirtied", async () => {
    api.PUT.mockImplementation(
      strictReply(reply.put("/api/planning/novels/{novel_id}/timeline-events/{event_id}", 200, EVENT), {
        params: { path: { novel_id: NOVEL_ID, event_id: EVENT.id } },
        body: {},
      }),
    );
    mount(harness((onClose) => (
      <EditEventDialog
        event={EVENT}
        chapters={CHAPTERS}
        openerId="opener"
        onClose={onClose}
        onRemove={() => {}}
      />
    )));
    openDialog();
    expect((field(catalogText(de, "planning.crud.titleLabel")) as HTMLInputElement).value).toBe("Unglück auf Station 7");
    expect((field(catalogText(de, "planning.crud.dateLabel")) as HTMLInputElement).value).toBe("14. Nov 2284");
    expect((field(catalogText(de, "planning.crud.chapterLabel")) as HTMLSelectElement).value).toBe(CHAPTER_ID);
    // The chips render as the row's names, each removable.
    expect(screen.getByText("Maya Chen")).toBeTruthy();
    expect(screen.getByText("Lin Chen")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "planning.crud.saveChanges") }));
    await waitFor(() => expect(api.PUT).toHaveBeenCalled());
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
    // Pristine in every field: the PUT carries an empty change set — the
    // server's exclude_unset leaves the row exactly as it stands.
    expect(api.PUT.mock.calls[0]![1].body).toEqual({});
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("carries ONLY the dirtied fields — a cleared chapter and position ride as null", async () => {
    api.PUT.mockImplementation(
      strictReply(
        reply.put("/api/planning/novels/{novel_id}/timeline-events/{event_id}", 200, EVENT),
        {
          params: { path: { novel_id: NOVEL_ID, event_id: EVENT.id } },
          body: {
            title: "Unglück auf Station 7 (überarbeitet)",
            chapter_id: null,
            position: null,
          },
        },
      ),
    );
    mount(harness((onClose) => (
      <EditEventDialog
        event={EVENT}
        chapters={CHAPTERS}
        openerId="opener"
        onClose={onClose}
        onRemove={() => {}}
      />
    )));
    openDialog();
    fireEvent.change(field(catalogText(de, "planning.crud.titleLabel")), { target: { value: "Unglück auf Station 7 (überarbeitet)" } });
    // Clearing the chapter: the placeholder option is the empty value.
    fireEvent.change(field(catalogText(de, "planning.crud.chapterLabel")), { target: { value: "" } });
    // Clearing the position: the empty input is the carried null.
    fireEvent.change(field(catalogText(de, "planning.crud.positionLabel")), { target: { value: "" } });

    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "planning.crud.saveChanges") }));
    await waitFor(() => expect(api.PUT).toHaveBeenCalled());
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.PUT).toHaveBeenCalledWith(
      "/api/planning/novels/{novel_id}/timeline-events/{event_id}",
      {
        params: { path: { novel_id: NOVEL_ID, event_id: EVENT.id } },
        body: {
          title: "Unglück auf Station 7 (überarbeitet)",
          chapter_id: null,
          position: null,
        },
      },
    );
  });

  it("removing a name chip dirties the names alone", async () => {
    api.PUT.mockImplementation(
      strictReply(reply.put("/api/planning/novels/{novel_id}/timeline-events/{event_id}", 200, EVENT), {
        params: { path: { novel_id: NOVEL_ID, event_id: EVENT.id } },
        body: { character_names: ["Maya Chen"] },
      }),
    );
    mount(harness((onClose) => (
      <EditEventDialog
        event={EVENT}
        chapters={CHAPTERS}
        openerId="opener"
        onClose={onClose}
        onRemove={() => {}}
      />
    )));
    openDialog();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "planning.crud.removeName").replace("{name}", "Lin Chen") }));
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "planning.crud.saveChanges") }));
    await waitFor(() => expect(api.PUT).toHaveBeenCalled());
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.PUT.mock.calls[0]![1].body).toEqual({ character_names: ["Maya Chen"] });
  });

  it("the edit's save commits a pending name draft into the PUT", async () => {
    api.PUT.mockImplementation(
      strictReply(reply.put("/api/planning/novels/{novel_id}/timeline-events/{event_id}", 200, EVENT), {
        params: { path: { novel_id: NOVEL_ID, event_id: EVENT.id } },
        body: { character_names: ["Maya Chen", "Lin Chen", "Rike"] },
      }),
    );
    mount(harness((onClose) => (
      <EditEventDialog
        event={EVENT}
        chapters={CHAPTERS}
        openerId="opener"
        onClose={onClose}
        onRemove={() => {}}
      />
    )));
    openDialog();
    const names = field(catalogText(de, "planning.crud.namesLabel")) as HTMLInputElement;
    fireEvent.change(names, { target: { value: "Rike" } });
    // Save straight from the focused name field: the row's names ride the
    // PUT with the draft committed — never silently dropped.
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "planning.crud.saveChanges") }));
    await waitFor(() => expect(api.PUT).toHaveBeenCalled());
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.PUT.mock.calls[0]![1].body).toMatchObject({
      character_names: ["Maya Chen", "Lin Chen", "Rike"],
    });
  });

  it("an uncommitted name draft holds the close paths without dirtying the row", () => {
    mount(harness((onClose) => (
      <EditEventDialog event={EVENT} chapters={CHAPTERS} openerId="opener" onClose={onClose} onRemove={() => {}} />
    )));
    // Pristine in every field — Escape closes (the row's own answers stand).
    openDialog();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();

    fireEvent.click(screen.getByText("opener"));
    const names = field(catalogText(de, "planning.crud.namesLabel")) as HTMLInputElement;
    fireEvent.change(names, { target: { value: "Rike" } });
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.getByRole("dialog")).toBeTruthy();
    // Committing the draft keeps the hold — a real name change now.
    fireEvent.keyDown(names, { key: "Enter" });
    expect(screen.getByText("Rike")).toBeTruthy();
    expect(screen.getByRole("dialog")).toBeTruthy();
  });

  it("the destructive remove hands off to the page, disabled while busy", async () => {
    let resolvePut!: (answer: ReturnType<typeof reply.put<"/api/planning/novels/{novel_id}/timeline-events/{event_id}", 200>>) => void;
    const answer = reply.put("/api/planning/novels/{novel_id}/timeline-events/{event_id}", 200, EVENT);
    const strict = strictReply(answer, {
      params: { path: { novel_id: NOVEL_ID, event_id: EVENT.id } },
      body: { title: "Geändert" },
    });
    api.PUT.mockImplementation((path: string, init?: unknown) => {
      strict(path, init);
      return new Promise<ReturnType<typeof reply.put<"/api/planning/novels/{novel_id}/timeline-events/{event_id}", 200>>>((resolve) => {
        resolvePut = resolve;
      });
    });
    const onRemove = vi.fn();
    mount(harness((onClose) => (
      <EditEventDialog event={EVENT} chapters={CHAPTERS} openerId="opener" onClose={onClose} onRemove={onRemove} />
    )));
    openDialog();
    const remove = screen.getByRole("button", { name: catalogText(de, "planning.crud.remove") });
    expect(remove).toBeTruthy();
    fireEvent.change(field(catalogText(de, "planning.crud.titleLabel")), { target: { value: "Geändert" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "planning.crud.saveChanges") }));
    await waitFor(() => expect(screen.getByRole("button", { name: catalogText(de, "planning.crud.busy") })).toBeTruthy());
    expect((remove as HTMLButtonElement).disabled).toBe(true);

    resolvePut(answer);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    const settled = await (api.PUT.mock.results[0]!.value as Promise<{ response: Response }>);
    expect(settled.response.status).toBe(200);
    // Idle again on a later mount: the remove hands off.
    cleanup();
    mount(harness((onClose) => (
      <EditEventDialog event={EVENT} chapters={CHAPTERS} openerId="opener" onClose={onClose} onRemove={onRemove} />
    )));
    fireEvent.click(screen.getByText("opener"));
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "planning.crud.remove") }));
    expect(onRemove).toHaveBeenCalledWith(EVENT);
  });
});

describe("DeleteEventDialog", () => {
  it("confirms the named loss; focus lands on the safe answer, the scrim does not dismiss", async () => {
    api.DELETE.mockImplementation(
      strictReply(reply.delete("/api/planning/novels/{novel_id}/timeline-events/{event_id}", 204, undefined), {
        params: { path: { novel_id: NOVEL_ID, event_id: EVENT.id } },
      }),
    );
    mount(harness((onClose) => (
      <DeleteEventDialog
        event={EVENT}
        novelId={NOVEL_ID}
        openerId="opener"
        onCancel={onClose}
        onDeleted={onClose}
      />
    )));
    openDialog();
    const dialog = screen.getByRole("alertdialog");
    expect(within(dialog).getByText(catalogText(de, "planning.crud.deleteTitle"))).toBeTruthy();
    expect(within(dialog).getByText(catalogText(de, "planning.crud.deleteBody").replace("{title}", EVENT.title))).toBeTruthy();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: catalogText(de, "planning.crud.cancel") }));

    const scrim = screen.getByTestId("modal-scrim-delete-event");
    expect(scrim.getAttribute("role")).toBe("presentation");
    fireEvent.mouseDown(scrim);
    expect(screen.getByRole("alertdialog")).toBeTruthy();

    fireEvent.click(within(dialog).getByRole("button", { name: catalogText(de, "planning.crud.deleteConfirm") }));
    await waitFor(() => expect(api.DELETE).toHaveBeenCalledWith(
      "/api/planning/novels/{novel_id}/timeline-events/{event_id}",
      { params: { path: { novel_id: NOVEL_ID, event_id: EVENT.id } } },
    ));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(204);
  });

  it("a refusal keeps the confirm standing and names the error with a retry", async () => {
    const expected = {
      params: { path: { novel_id: NOVEL_ID, event_id: EVENT.id } },
    };
    api.DELETE.mockImplementationOnce(
      strictReply(
        reply.delete("/api/planning/novels/{novel_id}/timeline-events/{event_id}", 409, {
          detail: "setup required",
        }),
        expected,
      ),
    ).mockImplementationOnce(
      strictReply(reply.delete("/api/planning/novels/{novel_id}/timeline-events/{event_id}", 204, undefined), expected),
    );
    mount(harness((onClose) => (
      <DeleteEventDialog
        event={EVENT}
        novelId={NOVEL_ID}
        openerId="opener"
        onCancel={onClose}
        onDeleted={onClose}
      />
    )));
    openDialog();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "planning.crud.deleteConfirm") }));
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "planning.crud.deleteError"))).toBeTruthy();
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(409);

    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "planning.crud.retry") }));
    await waitFor(() => expect(api.DELETE).toHaveBeenCalledTimes(2));
    expect(api.DELETE.mock.results[1]?.type).toBe("return");
    expect((api.DELETE.mock.results[1]!.value as { response: Response }).response.status).toBe(204);
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  });
});
describe("Task 8 D8: errors and hints ride the field they describe", () => {
  it("the date hint and an attempted blank title are named by their fields", async () => {
    mount(harness((onClose) => (
      <CreateEventDialog novelId={NOVEL_ID} chapters={CHAPTERS} openerId="opener" onClose={onClose} />
    )));
    openDialog();
    const date = field(catalogText(de, "planning.crud.dateLabel"));
    const dateHintId = date.getAttribute("aria-describedby");
    expect(dateHintId).toBeTruthy();
    expect(document.getElementById(dateHintId!)!.textContent).toBe(catalogText(de, "planning.crud.dateHint"));
    expect(date.getAttribute("aria-invalid")).not.toBe("true");

    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "planning.crud.save") }));
    const title = field(catalogText(de, "planning.crud.titleLabel"));
    expect(title.getAttribute("aria-invalid")).toBe("true");
    const errorId = title.getAttribute("aria-describedby");
    expect(errorId).toBeTruthy();
    expect(document.getElementById(errorId!)!.textContent).toBe(catalogText(de, "planning.crud.titleRequired"));
  });

  it("a fractional position names both its hint and its error", async () => {
    mount(harness((onClose) => (
      <CreateEventDialog novelId={NOVEL_ID} chapters={CHAPTERS} openerId="opener" onClose={onClose} />
    )));
    openDialog();
    fireEvent.change(field(catalogText(de, "planning.crud.titleLabel")), { target: { value: "Verlegung Transmitter L2" } });
    fireEvent.change(field(catalogText(de, "planning.crud.positionLabel")), { target: { value: "2.5" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "planning.crud.save") }));
    const position = field(catalogText(de, "planning.crud.positionLabel"));
    expect(position.getAttribute("aria-invalid")).toBe("true");
    const named = (position.getAttribute("aria-describedby") ?? "").split(" ");
    expect(named).toHaveLength(2);
    expect(document.getElementById(named[0]!)!.textContent).toBe(catalogText(de, "planning.crud.positionHint"));
    expect(document.getElementById(named[1]!)!.textContent).toBe(catalogText(de, "planning.crud.positionInteger"));
  });

  it("the names draft names its hint and a chip remove meets the 24px floor", () => {
    mount(harness((onClose) => (
      <CreateEventDialog novelId={NOVEL_ID} chapters={CHAPTERS} openerId="opener" onClose={onClose} />
    )));
    openDialog();
    const names = field(catalogText(de, "planning.crud.namesLabel")) as HTMLInputElement;
    const hintId = names.getAttribute("aria-describedby");
    expect(hintId).toBeTruthy();
    expect(document.getElementById(hintId!)!.textContent).toBe(catalogText(de, "planning.crud.namesHint"));
    fireEvent.change(names, { target: { value: "Maya Chen" } });
    fireEvent.keyDown(names, { key: "Enter" });
    expect(screen.getByRole("button", { name: /Maya Chen/ }).className).toContain("h-6");
  });
});

describe("Task 4 pins: the shared-Dialog face and focus contract (written pre-swap)", () => {
  // Literal class contracts, independent of the implementation consts:
  // the faces the shared Dialog must reproduce through its replacement
  // slots, overscroll included (the bespoke Modal appended
  // [overscroll-behavior:contain] at render; the consts alone lack it).
  const FOCUS_RING = "focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus";
  const FORM_PANEL_PIN =
    "max-h-[calc(100vh-2rem)] w-full max-w-sm space-y-3 overflow-y-auto rounded-[var(--radius-control)] border border-border bg-panel p-5 shadow-overlay [overscroll-behavior:contain]";
  const CONFIRM_PANEL_PIN =
    "max-h-[calc(100vh-2rem)] w-full max-w-xs space-y-2.5 overflow-y-auto rounded-[var(--radius-control)] border border-border bg-panel p-4 text-center shadow-overlay [overscroll-behavior:contain]";
  const SCRIM_PIN =
    "fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4 backdrop-blur-[1px] [overscroll-behavior:contain]";
  const SERIF_HEADING_PIN = "[font-family:var(--font-serif)] text-body font-semibold text-foreground";
  const CROSS_PIN =
    "flex h-6 w-6 shrink-0 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:text-foreground " +
    FOCUS_RING;
  const BADGE_PIN =
    "mx-auto flex h-8 w-8 items-center justify-center rounded-full border border-danger/30 bg-danger/10 text-danger";

  it("form face: exact panel/scrim strings, serif heading wired by id, no describedby, one cross held while dirty, landing on the title", () => {
    mount(harness((onClose) => (
      <CreateEventDialog novelId={NOVEL_ID} chapters={CHAPTERS} openerId="opener" onClose={onClose} />
    )));
    openDialog();
    const panel = screen.getByRole("dialog");
    expect(panel.className).toBe(FORM_PANEL_PIN);
    expect(screen.getByTestId("modal-scrim-create-event").className.trim()).toBe(SCRIM_PIN);
    const heading = screen.getByRole("heading", { name: catalogText(de, "planning.crud.createTitle") });
    expect(heading.className).toBe(SERIF_HEADING_PIN);
    expect(panel.getAttribute("aria-labelledby")).toBe(heading.id);
    expect(panel.getAttribute("aria-describedby")).toBeNull();
    expect(document.activeElement).toBe(field(catalogText(de, "planning.crud.titleLabel")));
    const crosses = screen.getAllByRole("button", { name: catalogText(de, "planning.crud.close") });
    expect(crosses).toHaveLength(1);
    const cross = crosses[0] as HTMLButtonElement;
    expect(cross.disabled).toBe(false);
    expect(cross.className.trim()).toBe(CROSS_PIN);
    fireEvent.change(field(catalogText(de, "planning.crud.titleLabel")), { target: { value: "x" } });
    expect(cross.disabled).toBe(true);
    expect(cross.className.trim()).toBe(`${CROSS_PIN} cursor-not-allowed opacity-50`);
    expect(screen.getAllByRole("button", { name: catalogText(de, "planning.crud.close") })).toHaveLength(1);
  });

  it("confirm face: exact panel/scrim strings, badge above the heading as a direct panel child, body id wired, no cross, landing on the safe answer", () => {
    mount(harness((onClose) => (
      <DeleteEventDialog event={EVENT} novelId={NOVEL_ID} openerId="opener" onCancel={onClose} onDeleted={onClose} />
    )));
    openDialog();
    const panel = screen.getByRole("alertdialog");
    expect(panel.className).toBe(CONFIRM_PANEL_PIN);
    expect(screen.getByTestId("modal-scrim-delete-event").className.trim()).toBe(SCRIM_PIN);
    const heading = screen.getByRole("heading", { name: catalogText(de, "planning.crud.deleteTitle") });
    expect(heading.className).toBe(SERIF_HEADING_PIN);
    expect(panel.getAttribute("aria-labelledby")).toBe(heading.id);
    const body = document.getElementById(panel.getAttribute("aria-describedby") ?? "");
    expect(body?.className).toBe("mt-0.5 text-meta leading-snug text-muted");
    expect(body?.textContent).toContain(EVENT.title);
    const badge = Array.from(panel.querySelectorAll("div")).find((el) => el.className === BADGE_PIN);
    expect(badge).toBeDefined();
    expect(badge?.parentElement).toBe(panel);
    expect(badge!.compareDocumentPosition(heading) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.queryByRole("button", { name: catalogText(de, "planning.crud.close") })).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: catalogText(de, "planning.crud.cancel") }));
  });

  it("busy face: the save door swaps to the exact busy word while cancel and cross are held", async () => {
    let resolvePost!: (answer: ReturnType<typeof reply.post<"/api/planning/novels/{novel_id}/timeline-events", 201>>) => void;
    const answer = reply.post("/api/planning/novels/{novel_id}/timeline-events", 201, EVENT);
    const strict = strictReply(answer, {
      params: { path: { novel_id: NOVEL_ID } },
      body: { title: "Neues Ereignis" },
    });
    api.POST.mockImplementation((path: string, init?: unknown) => {
      strict(path, init);
      return new Promise<ReturnType<typeof reply.post<"/api/planning/novels/{novel_id}/timeline-events", 201>>>((resolve) => {
        resolvePost = resolve;
      });
    });
    mount(harness((onClose) => (
      <CreateEventDialog novelId={NOVEL_ID} chapters={CHAPTERS} openerId="opener" onClose={onClose} />
    )));
    openDialog();
    fireEvent.change(field(catalogText(de, "planning.crud.titleLabel")), { target: { value: "Neues Ereignis" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "planning.crud.save") }));
    const busySave = await screen.findByRole("button", { name: catalogText(de, "planning.crud.busy") });
    expect(api.POST.mock.calls[0]![1].body).toEqual(createBody("Neues Ereignis"));
    expect((busySave as HTMLButtonElement).disabled).toBe(true);
    expect(
      (screen.getByRole("button", { name: catalogText(de, "planning.crud.cancel") }) as HTMLButtonElement).disabled,
    ).toBe(true);
    expect(
      (screen.getByRole("button", { name: catalogText(de, "planning.crud.close") }) as HTMLButtonElement).disabled,
    ).toBe(true);
    resolvePost(answer);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const settled = await (api.POST.mock.results[0]!.value as Promise<{ response: Response }>);
    expect(settled.response.status).toBe(201);
  });

  it("suspended contract: inert/hidden/pointer-events stood down, trap off, no return-focus on suspend, re-focus on unsuspend", () => {
    const onClose = vi.fn();
    function SuspendHarness({ suspended }: { suspended: boolean }) {
      return (
        <>
          <button type="button" id="elsewhere">
            anderswo
          </button>
          <EditEventDialog
            event={EVENT}
            chapters={CHAPTERS}
            openerId="opener"
            onClose={onClose}
            onRemove={() => {}}
            suspended={suspended}
          />
        </>
      );
    }
    function tree(suspended: boolean) {
      return (
        <QueryClientProvider client={queryClient}>
          <SuspendHarness suspended={suspended} />
        </QueryClientProvider>
      );
    }
    const { rerender } = render(tree(false));
    const title = field(catalogText(de, "planning.crud.titleLabel"));
    expect(document.activeElement).toBe(title);
    const elsewhere = document.getElementById("elsewhere") as HTMLElement;
    elsewhere.focus();
    rerender(tree(true));
    const scrim = screen.getByTestId("modal-scrim-edit-event");
    expect(scrim.getAttribute("aria-hidden")).toBe("true");
    expect(scrim.className).toContain("pointer-events-none");
    const panel = scrim.firstElementChild as HTMLElement;
    expect(panel.hasAttribute("inert")).toBe(true);
    // Suspending never fires the unmount return: focus stays where it stood.
    expect(document.activeElement).toBe(elsewhere);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.mouseDown(scrim);
    expect(onClose).not.toHaveBeenCalled();
    rerender(tree(false));
    expect(scrim.getAttribute("aria-hidden")).toBeNull();
    expect(panel.hasAttribute("inert")).toBe(false);
    // Unsuspending re-runs the landing on the title field.
    expect(document.activeElement).toBe(title);
  });
});

describe("Task 4 sanctioned delta: the footer pairs ride the shared Button at the sm rung", () => {
  // Measured bespoke heights (tokens): text-meta line 0.75rem x 1.42 =
  // 17.04px + py-1.5 12px = 29.04px borderless; the bordered door +2px
  // -> footer row 31.04px. Nearest rung sm (h-8 = 32px, ~1px on the
  // row; the borderless door overshoots +2.96px — the mixed-border
  // reading spec §3(a) sanctions). Exact shared-Button strings at sm.
  const BUTTON_BASE =
    "inline-flex items-center justify-center gap-1.5 rounded-[var(--radius-control)] transition-colors disabled:cursor-not-allowed disabled:opacity-60 ";
  const BUTTON_TAIL = " h-8 px-3 text-meta focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus";
  const PRIMARY_SM_PIN = `${BUTTON_BASE}bg-primary font-semibold text-primary-foreground hover:bg-primary/90${BUTTON_TAIL}`;
  const SECONDARY_SM_PIN = `${BUTTON_BASE}border border-border bg-card text-foreground hover:bg-soft${BUTTON_TAIL}`;
  const DESTRUCTIVE_SM_PIN = `${BUTTON_BASE}border border-danger text-danger hover:bg-danger/10${BUTTON_TAIL}`;

  it("form pair: cancel secondary exact, save primary exact, busy gains aria-busy and the shared spinner", async () => {
    let resolvePost!: (answer: ReturnType<typeof reply.post<"/api/planning/novels/{novel_id}/timeline-events", 201>>) => void;
    const answer = reply.post("/api/planning/novels/{novel_id}/timeline-events", 201, EVENT);
    const strict = strictReply(answer, {
      params: { path: { novel_id: NOVEL_ID } },
      body: { title: "Neues Ereignis" },
    });
    api.POST.mockImplementation((path: string, init?: unknown) => {
      strict(path, init);
      return new Promise<ReturnType<typeof reply.post<"/api/planning/novels/{novel_id}/timeline-events", 201>>>((resolve) => {
        resolvePost = resolve;
      });
    });
    mount(harness((onClose) => (
      <CreateEventDialog novelId={NOVEL_ID} chapters={CHAPTERS} openerId="opener" onClose={onClose} />
    )));
    openDialog();
    expect(screen.getByRole("button", { name: catalogText(de, "planning.crud.cancel") }).className.trim()).toBe(
      SECONDARY_SM_PIN,
    );
    expect(screen.getByRole("button", { name: catalogText(de, "planning.crud.save") }).className.trim()).toBe(
      PRIMARY_SM_PIN,
    );
    fireEvent.change(field(catalogText(de, "planning.crud.titleLabel")), { target: { value: "Neues Ereignis" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "planning.crud.save") }));
    const busySave = await screen.findByRole("button", { name: catalogText(de, "planning.crud.busy") });
    expect(api.POST.mock.calls[0]![1].body).toEqual(createBody("Neues Ereignis"));
    expect(busySave.className.trim()).toBe(PRIMARY_SM_PIN);
    expect(busySave.getAttribute("aria-busy")).toBe("true");
    expect(busySave.querySelector(".animate-spin")).not.toBeNull();
    resolvePost(answer);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const settled = await (api.POST.mock.results[0]!.value as Promise<{ response: Response }>);
    expect(settled.response.status).toBe(201);
  });

  it("confirm pair: the safe answer keeps its historic primary face exact (never repainted secondary), the destructive door exact with its consequence title, busy swaps the word", async () => {
    const strict = strictReply(reply.delete("/api/planning/novels/{novel_id}/timeline-events/{event_id}", 204, undefined), {
      params: { path: { novel_id: NOVEL_ID, event_id: EVENT.id } },
    });
    api.DELETE.mockImplementation((path: string, init?: unknown) => {
      strict(path, init);
      return new Promise(() => {});
    });
    mount(harness((onClose) => (
      <DeleteEventDialog event={EVENT} novelId={NOVEL_ID} openerId="opener" onCancel={onClose} onDeleted={onClose} />
    )));
    openDialog();
    const cancel = screen.getByRole("button", { name: catalogText(de, "planning.crud.cancel") });
    expect(cancel.className.trim()).toBe(PRIMARY_SM_PIN);
    expect(cancel.className).not.toContain("hover:bg-soft");
    const confirm = screen.getByRole("button", { name: catalogText(de, "planning.crud.deleteConfirm") });
    expect(confirm.className.trim()).toBe(DESTRUCTIVE_SM_PIN);
    expect(confirm.getAttribute("title")).toBe(catalogText(de, "planning.crud.deleteNote"));
    fireEvent.click(confirm);
    const busy = await screen.findByRole("button", { name: catalogText(de, "planning.crud.deleteBusy") });
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect((busy as HTMLButtonElement).disabled).toBe(true);
    expect(busy.getAttribute("aria-busy")).toBe("true");
    expect(busy.querySelector(".animate-spin")).not.toBeNull();
    expect(busy.getAttribute("title")).toBe(catalogText(de, "planning.crud.deleteNote"));
  });
});
