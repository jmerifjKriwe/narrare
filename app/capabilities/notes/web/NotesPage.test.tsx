// @vitest-environment jsdom
/**
 * The scratchpad page (2.7) — driven through the real API seam (the
 * client mocked at its module boundary, the house pattern): capture an
 * untitled note in one action, select a card into the editor, render the
 * Markdown preview, narrow by the type chips, and delete behind the
 * confirm. The face speaks du-tone in all three catalogs.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  RouterProvider,
} from "@tanstack/react-router";
import { cleanup, configure, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import type { Note } from "@shell/lib/api/client";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de } from "@shell/lib/test/catalogs";

import { NotesPage } from "./NotesPage";

const api = apiMock();
configure({ asyncUtilTimeout: 5000 });

/** Notes routes declare no 5xx in the schema, but a local service can still
 *  answer a transient server fault. Build the answer through reply.* so
 *  strictReply keeps proving the path, params and body. */
function serverFault(
  method: "post" | "patch" | "delete",
  path: string,
  status: 500 | 503,
  body: unknown,
): { error: unknown; response: Response } {
  const build = reply[method] as unknown as (
    path: string,
    status: number,
    body: unknown,
  ) => { error: unknown; response: Response };
  return build(path, status, body);
}

const STAMP = "2026-11-14T09:41:00Z";

function noteRow(overrides: Partial<Note> & { id: string }): Note {
  return {
    title: null,
    note_type: "other",
    body: "a thought",
    tags: [],
    created_at: STAMP,
    updated_at: STAMP,
    ...overrides,
  };
}

let store: Note[];
let counter: number;
/** A deferred failure gate for the next GET: armed by a test, released by hand. */
let holdNextGet = false;
let releaseHeldGet: (() => void) | null = null;
/** The next GET answers the declared 422 instead of the list. */
let failNextGet = false;

function serve() {
  api.GET.mockImplementation(
    (path: string, init?: { params?: { query?: { note_type?: string; tag?: string; q?: string } } }) => {
      if (path !== "/api/notes") throw new Error(`unexpected GET: ${path}`);
      const query = init?.params?.query ?? {};
      const compute = () => {
        let rows = store;
      if (query.note_type !== undefined) rows = rows.filter((n) => n.note_type === query.note_type);
      if (query.tag !== undefined) rows = rows.filter((n) => n.tags.includes(query.tag!.toLowerCase()));
      if (query.q !== undefined) {
        const needle = query.q.toLowerCase();
        rows = rows.filter(
          (n) =>
            n.body.toLowerCase().includes(needle) ||
            (n.title ?? "").toLowerCase().includes(needle),
        );
      }
        return rows;
      };
      if (failNextGet) {
        failNextGet = false;
        return Promise.resolve(
          reply.get("/api/notes", 422, {
            detail: [{ loc: ["query"], msg: "refresh failed", type: "value_error" }],
          }),
        );
      }
      if (holdNextGet) {
        holdNextGet = false;
        return new Promise((resolve) => {
          releaseHeldGet = () => resolve(reply.get("/api/notes", 200, compute()));
        });
      }
      return Promise.resolve(reply.get("/api/notes", 200, compute()));
    },
  );
  api.POST.mockImplementation(
    (path: string, init?: { body?: { title?: string | null; note_type?: string; body?: string; tags?: string[] } }) => {
      if (path !== "/api/notes") throw new Error(`unexpected POST: ${path}`);
      counter += 1;
      const body = init?.body ?? {};
      const note: Note = {
        id: `note-${counter}`,
        title: body.title ?? null,
        note_type: body.note_type ?? "other",
        body: body.body ?? "",
        tags: body.tags ?? [],
        created_at: STAMP,
        updated_at: STAMP,
      };
      store = [note, ...store];
      return Promise.resolve(reply.post("/api/notes", 201, note));
    },
  );
  api.PATCH.mockImplementation(
    (path: string, init?: { params?: { path?: { note_id?: string } }; body?: Partial<Note> }) => {
      if (path !== "/api/notes/{note_id}") throw new Error(`unexpected PATCH: ${path}`);
      const id = init?.params?.path?.note_id ?? "";
      const found = store.find((n) => n.id === id);
      if (found === undefined) {
        return Promise.resolve(
          reply.patch("/api/notes/{note_id}", 404, {
            detail: { code: "not-found", detail: "note not found" },
          }),
        );
      }
      const body = init?.body ?? {};
      const updated: Note = {
        ...found,
        // The server's own normalization and stamp, so the mock never lies
        // about a save: trim/lowercase the fields, move updated_at.
        ...(Object.hasOwn(body, "title")
          ? { title: body.title !== null && body.title !== undefined && body.title.trim() !== "" ? body.title.trim() : null }
          : {}),
        updated_at: "2026-11-16T10:00:00Z",
        ...(Object.hasOwn(body, "note_type") ? { note_type: body.note_type ?? found.note_type } : {}),
        ...(Object.hasOwn(body, "body") ? { body: body.body ?? found.body } : {}),
        ...(Object.hasOwn(body, "tags") ? { tags: body.tags ?? found.tags } : {}),
      };
      store = store.map((n) => (n.id === id ? updated : n));
      return Promise.resolve(reply.patch("/api/notes/{note_id}", 200, updated));
    },
  );
  api.DELETE.mockImplementation(
    (path: string, init?: { params?: { path?: { note_id?: string } } }) => {
      if (path !== "/api/notes/{note_id}") throw new Error(`unexpected DELETE: ${path}`);
      const id = init?.params?.path?.note_id ?? "";
      store = store.filter((n) => n.id !== id);
      return Promise.resolve(reply.delete("/api/notes/{note_id}", 204, undefined));
    },
  );
}

async function renderNotes() {
  const root = createRootRoute({ component: () => <Outlet /> });
  const notes = createRoute({
    getParentRoute: () => root,
    path: "/notes",
    component: NotesPage,
  });
  const standby = createRoute({
    getParentRoute: () => root,
    path: "/standby",
    component: () => <p>standby face</p>,
  });
  const router = createRouter({
    routeTree: root.addChildren([notes, standby]),
    history: createMemoryHistory({ initialEntries: ["/notes"] }),
  });
  await router.load();
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

beforeEach(() => {
  applyLocale("de");
  vi.stubGlobal("navigator", { language: "de-DE", languages: ["de-DE"] });
  store = [];
  counter = 0;
  holdNextGet = false;
  releaseHeldGet = null;
  failNextGet = false;
  serve();
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.clearAllMocks();
});

describe("the scratchpad page", () => {
  it("shows the honest empty state and opens the capture form from its door", async () => {
    await renderNotes();
    expect(await screen.findByText(catalogText(de, "notes.emptyTitle"))).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "notes.emptyDoor") }));
    expect(await screen.findByLabelText(catalogText(de, "notes.titleLabel"))).toBeTruthy();
    expect(screen.getByLabelText(catalogText(de, "notes.bodyLabel"))).toBeTruthy();
  });

  it("captures an untitled note in one action and lists it", async () => {
    await renderNotes();
    await screen.findByText(catalogText(de, "notes.emptyTitle"));

    fireEvent.click(screen.getByTestId("notes-new"));
    fireEvent.change(await screen.findByLabelText(catalogText(de, "notes.bodyLabel")), {
      target: { value: "a thought on a walk" },
    });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "notes.save") }));

    const card = await screen.findByTestId("note-card-note-1");
    expect(card.textContent).toContain("a thought on a walk");
    expect(api.POST).toHaveBeenCalled();
  });

  it("selects a card into the editor and renders the Markdown preview", async () => {
    store = [
      noteRow({ id: "n1", title: "Omissions", note_type: "concept", body: "the narrator **never** describes the wing", tags: ["pov"] }),
      noteRow({ id: "n2", note_type: "question", body: "how did telegraph repairs work?" }),
    ];
    await renderNotes();

    const untitled = await screen.findByTestId("note-card-n2");
    expect(untitled.textContent).toContain("telegraph repairs");
    fireEvent.click(screen.getByTestId("note-card-n1"));

    const title = (await screen.findByLabelText(catalogText(de, "notes.titleLabel"))) as HTMLInputElement;
    await waitFor(() => expect(title.value).toBe("Omissions"));

    fireEvent.click(screen.getByTestId("notes-tab-preview"));
    const preview = await screen.findByTestId("notes-preview");
    expect(preview.querySelector("strong")?.textContent).toBe("never");
  });

  it("narrows the list by the type chips through the server filter", async () => {
    store = [
      noteRow({ id: "n1", note_type: "idea", body: "an opening in an archive" }),
      noteRow({ id: "n2", note_type: "question", body: "a telegraph question" }),
    ];
    await renderNotes();
    expect(await screen.findByTestId("note-card-n2")).toBeTruthy();

    fireEvent.click(screen.getByTestId("notes-type-idea"));
    await waitFor(() => expect(screen.queryByTestId("note-card-n2")).toBeNull());
    expect(await screen.findByTestId("note-card-n1")).toBeTruthy();
  });

  it("deletes behind the confirm and the card is gone", async () => {
    store = [noteRow({ id: "n1", title: "Doomed", body: "to be deleted" })];
    await renderNotes();

    fireEvent.click(await screen.findByTestId("note-card-n1"));
    fireEvent.click(await screen.findByRole("button", { name: catalogText(de, "notes.delete") }));
    expect(await screen.findByRole("alertdialog")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "notes.deleteConfirm") }));
    await waitFor(() => expect(screen.queryByTestId("note-card-n1")).toBeNull());
    expect(api.DELETE).toHaveBeenCalled();
  });

  it("refuses an empty body on the field, without a write", async () => {
    await renderNotes();
    await screen.findByText(catalogText(de, "notes.emptyTitle"));

    fireEvent.click(screen.getByTestId("notes-new"));
    await screen.findByLabelText(catalogText(de, "notes.bodyLabel"));
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "notes.save") }));

    expect(await screen.findByText(catalogText(de, "notes.bodyRequired"))).toBeTruthy();
    expect(api.POST).not.toHaveBeenCalled();
  });

  it("keeps the search input mounted and focused while typing (M1)", async () => {
    store = [noteRow({ id: "n1", note_type: "idea", body: "an archive opening" })];
    await renderNotes();
    await screen.findByTestId("note-card-n1");

    const search = screen.getByTestId("notes-search");
    (search as HTMLElement).focus();
    fireEvent.change(search, { target: { value: "a" } });
    fireEvent.change(search, { target: { value: "ar" } });
    fireEvent.change(search, { target: { value: "arc" } });

    expect(document.activeElement).toBe(search);
    expect((search as HTMLInputElement).value).toBe("arc");
  });

  it("asks before discarding unsaved edits when switching notes (M2)", async () => {
    store = [
      noteRow({ id: "n1", title: "One", body: "first body" }),
      noteRow({ id: "n2", title: "Two", body: "second body" }),
    ];
    await renderNotes();
    const body = (await screen.findByLabelText(
      catalogText(de, "notes.bodyLabel"),
    )) as HTMLTextAreaElement;
    await waitFor(() => expect(body.value).toBe("first body"));

    fireEvent.change(body, { target: { value: "unsaved edits" } });
    fireEvent.click(screen.getByTestId("note-card-n2"));
    expect(await screen.findByRole("alertdialog")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "notes.cancel") }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(body.value).toBe("unsaved edits");

    fireEvent.click(screen.getByTestId("note-card-n2"));
    fireEvent.click(
      await screen.findByRole("button", { name: catalogText(de, "notes.discardConfirm") }),
    );
    await waitFor(() => expect(body.value).toBe("second body"));
  });

  it("saving an empty body from Preview returns to Write with the error (L1)", async () => {
    await renderNotes();
    await screen.findByText(catalogText(de, "notes.emptyTitle"));

    fireEvent.click(screen.getByTestId("notes-new"));
    fireEvent.click(await screen.findByTestId("notes-tab-preview"));
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "notes.save") }));

    expect(await screen.findByText(catalogText(de, "notes.bodyRequired"))).toBeTruthy();
    expect(screen.getByTestId("notes-tab-write").getAttribute("aria-pressed")).toBe("true");
    await waitFor(() => expect(document.activeElement?.id).toBe("note-body"));
    expect(api.POST).not.toHaveBeenCalled();
  });

  it("reconciles a clean editor with the refreshed row, preserves dirty typing (H1)", async () => {
    store = [noteRow({ id: "n1", body: "version one" })];
    await renderNotes();
    const body = (await screen.findByLabelText(
      catalogText(de, "notes.bodyLabel"),
    )) as HTMLTextAreaElement;
    await waitFor(() => expect(body.value).toBe("version one"));

    store[0] = { ...store[0]!, body: "version two", updated_at: "2026-11-15T10:00:00Z" };
    fireEvent.change(screen.getByTestId("notes-search"), { target: { value: "version" } });
    await waitFor(() => expect(body.value).toBe("version two"));

    fireEvent.change(body, { target: { value: "my unsaved words" } });
    store[0] = { ...store[0]!, body: "version three", updated_at: "2026-11-16T10:00:00Z" };
    fireEvent.change(screen.getByTestId("notes-search"), { target: { value: "version t" } });
    await waitFor(() =>
      expect(screen.getByTestId("note-card-n1").textContent).toContain("version three"),
    );
    expect(body.value).toBe("my unsaved words");
  });

  it("guards a dirty new-note draft when selecting a card (M2)", async () => {
    store = [noteRow({ id: "n1", body: "first body" })];
    await renderNotes();
    const body = (await screen.findByLabelText(
      catalogText(de, "notes.bodyLabel"),
    )) as HTMLTextAreaElement;
    await waitFor(() => expect(body.value).toBe("first body"));

    fireEvent.click(screen.getByTestId("notes-new"));
    fireEvent.change(body, { target: { value: "draft text" } });
    fireEvent.click(screen.getByTestId("note-card-n1"));
    expect(await screen.findByRole("alertdialog")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "notes.cancel") }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(body.value).toBe("draft text");

    fireEvent.click(screen.getByTestId("note-card-n1"));
    fireEvent.click(
      await screen.findByRole("button", { name: catalogText(de, "notes.discardConfirm") }),
    );
    await waitFor(() => expect(body.value).toBe("first body"));
  });

  it("guards New note while editing dirty, and same-card clicks ask nothing (M2)", async () => {
    store = [
      noteRow({ id: "n1", body: "first body" }),
      noteRow({ id: "n2", body: "second body" }),
    ];
    await renderNotes();
    const body = (await screen.findByLabelText(
      catalogText(de, "notes.bodyLabel"),
    )) as HTMLTextAreaElement;
    await waitFor(() => expect(body.value).toBe("first body"));

    fireEvent.change(body, { target: { value: "unsaved edits" } });
    fireEvent.click(screen.getByTestId("note-card-n1"));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(body.value).toBe("unsaved edits");

    fireEvent.click(screen.getByTestId("notes-new"));
    expect(await screen.findByRole("alertdialog")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "notes.cancel") }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(body.value).toBe("unsaved edits");
  });

  it("resyncs after a no-op save so the editor is clean again (review low)", async () => {
    store = [
      noteRow({ id: "n1", title: "One", body: "first body" }),
      noteRow({ id: "n2", title: "Two", body: "second body" }),
    ];
    await renderNotes();
    const title = (await screen.findByLabelText(
      catalogText(de, "notes.titleLabel"),
    )) as HTMLInputElement;
    await waitFor(() => expect(title.value).toBe("One"));

    fireEvent.change(title, { target: { value: "  One  " } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "notes.save") }));
    await waitFor(() => expect(title.value).toBe("One"));

    fireEvent.click(screen.getByTestId("note-card-n2"));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    const body = screen.getByLabelText(catalogText(de, "notes.bodyLabel")) as HTMLTextAreaElement;
    await waitFor(() => expect(body.value).toBe("second body"));
  });

  it("holds a route leave while dirty and asks before discarding (review medium)", async () => {
    store = [noteRow({ id: "n1", body: "first body" })];
    const router = await renderNotes();
    const body = (await screen.findByLabelText(
      catalogText(de, "notes.bodyLabel"),
    )) as HTMLTextAreaElement;
    await waitFor(() => expect(body.value).toBe("first body"));

    fireEvent.change(body, { target: { value: "unsaved edits" } });
    router.history.push("/standby");
    expect(await screen.findByRole("alertdialog")).toBeTruthy();
    expect(screen.getByTestId("notes-page")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "notes.cancel") }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(screen.getByTestId("notes-page")).toBeTruthy();

    router.history.push("/standby");
    fireEvent.click(
      await screen.findByRole("button", { name: catalogText(de, "notes.discardConfirm") }),
    );
    expect(await screen.findByText("standby face")).toBeTruthy();
  });

  it("does not adopt a stale row while the post-delete refetch is held (H1 gate)", async () => {
    store = [
      noteRow({ id: "n1", body: "first body" }),
      noteRow({ id: "n2", body: "second body" }),
    ];
    await renderNotes();
    const body = (await screen.findByLabelText(
      catalogText(de, "notes.bodyLabel"),
    )) as HTMLTextAreaElement;
    await waitFor(() => expect(body.value).toBe("first body"));

    holdNextGet = true;
    fireEvent.click(screen.getByTestId("notes-delete"));
    fireEvent.click(
      await screen.findByRole("button", { name: catalogText(de, "notes.deleteConfirm") }),
    );

    // The selection cleared with the delete; while the refetch is held the
    // editor must stay closed — adopting the placeholder row would open
    // the pre-delete list's first entry as if it were current.
    await waitFor(() =>
      expect(screen.queryByLabelText(catalogText(de, "notes.bodyLabel"))).toBeNull(),
    );

    releaseHeldGet?.();
    const reopened = (await screen.findByLabelText(
      catalogText(de, "notes.bodyLabel"),
    )) as HTMLTextAreaElement;
    await waitFor(() => expect(reopened.value).toBe("second body"));
  });

  it("keeps the saved snapshot when the list refresh fails (round-2 H1)", async () => {
    store = [noteRow({ id: "n1", body: "version one" })];
    await renderNotes();
    const body = (await screen.findByLabelText(
      catalogText(de, "notes.bodyLabel"),
    )) as HTMLTextAreaElement;
    await waitFor(() => expect(body.value).toBe("version one"));

    // The save succeeds, its invalidation refetch fails: the cache keeps
    // the pre-save row while the editor holds the saved one.
    failNextGet = true;
    fireEvent.change(body, { target: { value: "saved edit" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "notes.save") }));

    await waitFor(() =>
      expect(screen.getByRole("button", { name: catalogText(de, "notes.retry") })).toBeTruthy(),
    );
    expect(body.value).toBe("saved edit");
    // A retry that succeeds reconciles to the server row, never backwards:
    // the server moved on meanwhile and the editor follows it.
    store[0] = { ...store[0]!, body: "server moved on", updated_at: "2026-11-17T10:00:00Z" };
    (screen.getByRole("button", { name: catalogText(de, "notes.retry") }) as HTMLElement).click();
    await waitFor(() => expect(body.value).toBe("server moved on"));
  });

  it("keeps the leave guard armed while the delete confirm stands (round-2 M)", async () => {
    store = [noteRow({ id: "n1", body: "first body" })];
    const router = await renderNotes();
    const body = (await screen.findByLabelText(
      catalogText(de, "notes.bodyLabel"),
    )) as HTMLTextAreaElement;
    await waitFor(() => expect(body.value).toBe("first body"));

    fireEvent.change(body, { target: { value: "unsaved edits" } });
    fireEvent.click(screen.getByTestId("notes-delete"));
    expect(await screen.findByRole("alertdialog")).toBeTruthy();

    // Back/refresh while the delete is undecided: the blocker holds the
    // leave, and its own dialog waits behind the delete confirm.
    router.history.push("/standby");
    expect(screen.queryByText(catalogText(de, "notes.discardTitle"))).toBeNull();
    expect(screen.getByText(catalogText(de, "notes.deleteTitle"))).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "notes.cancel") }));
    expect(await screen.findByText(catalogText(de, "notes.discardTitle"))).toBeTruthy();
  });

  it("keeps the new-note draft and retries after the create is refused (422 sentence)", async () => {
    await renderNotes();
    await screen.findByText(catalogText(de, "notes.emptyTitle"));

    fireEvent.click(screen.getByTestId("notes-new"));
    const title = (await screen.findByLabelText(catalogText(de, "notes.titleLabel"))) as HTMLInputElement;
    const body = screen.getByLabelText(catalogText(de, "notes.bodyLabel")) as HTMLTextAreaElement;
    const tags = screen.getByLabelText(catalogText(de, "notes.tagsLabel")) as HTMLInputElement;
    fireEvent.change(title, { target: { value: "Draft" } });
    fireEvent.change(body, { target: { value: "keep this draft" } });
    fireEvent.change(tags, { target: { value: "one, two" } });

    const payload = {
      title: "Draft",
      note_type: "other",
      body: "keep this draft",
      tags: ["one", "two"],
    };
    api.POST.mockImplementationOnce(
      strictReply(reply.post("/api/notes", 422, { detail: "a tag is too long" }), { body: payload }),
    );

    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "notes.save") }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(catalogText(de, "notes.saveError"));
    expect(alert.textContent).not.toContain("a tag is too long");
    expect(title.value).toBe("Draft");
    expect(body.value).toBe("keep this draft");
    expect(tags.value).toBe("one, two");
    const fieldset = (body as HTMLElement).closest("fieldset");
    expect(fieldset).toBeTruthy();
    expect((fieldset as HTMLFieldSetElement).disabled).toBe(false);
    expect(screen.queryByTestId("note-card-note-1")).toBeNull();
    expect(api.POST.mock.results[0]?.type).toBe("return");

    const created = noteRow({
      id: "note-1",
      title: "Draft",
      body: "keep this draft",
      tags: ["one", "two"],
    });
    store = [created, ...store];
    api.POST.mockImplementationOnce(
      strictReply(reply.post("/api/notes", 201, created), { body: payload }),
    );
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "notes.retry") }));

    expect(await screen.findByTestId("note-card-note-1")).toBeTruthy();
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    expect(api.POST).toHaveBeenNthCalledWith(1, "/api/notes", { body: payload });
    expect(api.POST).toHaveBeenNthCalledWith(2, "/api/notes", { body: payload });
    expect(api.POST.mock.results[1]?.type).toBe("return");
  });

  it("keeps the edited draft and retries after a transient update fault (503)", async () => {
    store = [noteRow({ id: "n1", title: "One", body: "first body" })];
    await renderNotes();
    const body = (await screen.findByLabelText(
      catalogText(de, "notes.bodyLabel"),
    )) as HTMLTextAreaElement;
    await waitFor(() => expect(body.value).toBe("first body"));
    const title = screen.getByLabelText(catalogText(de, "notes.titleLabel")) as HTMLInputElement;
    fireEvent.change(title, { target: { value: "Revised" } });
    fireEvent.change(body, { target: { value: "revised body" } });

    const payload = {
      title: "Revised",
      note_type: "other",
      body: "revised body",
      tags: [],
    };
    const rawDetail = "the notes store is temporarily unavailable";
    api.PATCH.mockImplementationOnce(
      strictReply(serverFault("patch", "/api/notes/{note_id}", 503, { detail: rawDetail }), {
        params: { path: { note_id: "n1" } },
        body: payload,
      }),
    );

    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "notes.save") }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(catalogText(de, "notes.saveError"));
    expect(alert.textContent).not.toContain(rawDetail);
    expect(title.value).toBe("Revised");
    expect(body.value).toBe("revised body");
    // The note and its owner are still there: the row stays and no optimistic edit lands.
    expect(screen.getByTestId("note-card-n1").textContent).toContain("first body");
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect(
      (api.PATCH.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(503);

    const updated: Note = {
      ...store[0]!,
      title: "Revised",
      body: "revised body",
      updated_at: "2026-11-16T10:00:00Z",
    };
    store = [updated];
    api.PATCH.mockImplementationOnce(
      strictReply(reply.patch("/api/notes/{note_id}", 200, updated), {
        params: { path: { note_id: "n1" } },
        body: payload,
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "notes.retry") }));

    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    await waitFor(() =>
      expect(screen.getByTestId("note-card-n1").textContent).toContain("revised body"),
    );
    expect(api.PATCH).toHaveBeenNthCalledWith(1, "/api/notes/{note_id}", {
      params: { path: { note_id: "n1" } },
      body: payload,
    });
    expect(api.PATCH).toHaveBeenNthCalledWith(2, "/api/notes/{note_id}", {
      params: { path: { note_id: "n1" } },
      body: payload,
    });
    expect(api.PATCH.mock.results[1]?.type).toBe("return");
  });

  it("shows the save error when the update answers coded 404 and drops the vanished note from the list", async () => {
    store = [noteRow({ id: "n1", title: "One", body: "first body" })];
    await renderNotes();
    const body = (await screen.findByLabelText(
      catalogText(de, "notes.bodyLabel"),
    )) as HTMLTextAreaElement;
    await waitFor(() => expect(body.value).toBe("first body"));
    const title = screen.getByLabelText(catalogText(de, "notes.titleLabel")) as HTMLInputElement;
    fireEvent.change(title, { target: { value: "Revised" } });
    fireEvent.change(body, { target: { value: "revised body" } });

    const payload = {
      title: "Revised",
      note_type: "other",
      body: "revised body",
      tags: [],
    };
    api.PATCH.mockImplementationOnce(
      strictReply(
        reply.patch("/api/notes/{note_id}", 404, {
          detail: { code: "not-found", detail: "note not found" },
        }),
        { params: { path: { note_id: "n1" } }, body: payload },
      ),
    );
    // The note is gone on the server: the post-write refetch answers an
    // empty list, never resurrecting the row from the mock store.
    store = [];

    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "notes.save") }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(catalogText(de, "notes.saveError"));
    expect(alert.textContent).not.toContain("note not found");
    expect(title.value).toBe("Revised");
    expect(body.value).toBe("revised body");
    expect(await screen.findByText(catalogText(de, "notes.emptyTitle"))).toBeTruthy();
    expect(screen.queryByTestId("note-card-n1")).toBeNull();
    expect(api.PATCH).toHaveBeenNthCalledWith(1, "/api/notes/{note_id}", {
      params: { path: { note_id: "n1" } },
      body: payload,
    });
    const answered = api.PATCH.mock.results[0]?.value as { response?: Response } | undefined;
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect(answered?.response?.status).toBe(404);
  });

  it("keeps the note and the delete dialog after a transient delete fault, then retries (503)", async () => {
    store = [noteRow({ id: "n1", title: "Doomed", body: "to be deleted" })];
    await renderNotes();

    fireEvent.click(await screen.findByTestId("note-card-n1"));
    fireEvent.click(await screen.findByRole("button", { name: catalogText(de, "notes.delete") }));
    expect(await screen.findByRole("alertdialog")).toBeTruthy();

    const rawDetail = "the notes store is temporarily unavailable";
    api.DELETE.mockImplementationOnce(
      strictReply(serverFault("delete", "/api/notes/{note_id}", 503, { detail: rawDetail }), {
        params: { path: { note_id: "n1" } },
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "notes.deleteConfirm") }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(catalogText(de, "notes.deleteError"));
    expect(alert.textContent).not.toContain(rawDetail);
    expect(screen.getByRole("alertdialog")).toBeTruthy();
    expect(screen.getByTestId("note-card-n1")).toBeTruthy();
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect(
      (api.DELETE.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(503);

    store = [];
    api.DELETE.mockImplementationOnce(
      strictReply(reply.delete("/api/notes/{note_id}", 204, undefined), {
        params: { path: { note_id: "n1" } },
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "notes.retry") }));

    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    await waitFor(() => expect(screen.queryByTestId("note-card-n1")).toBeNull());
    expect(api.DELETE).toHaveBeenNthCalledWith(1, "/api/notes/{note_id}", {
      params: { path: { note_id: "n1" } },
    });
    expect(api.DELETE).toHaveBeenNthCalledWith(2, "/api/notes/{note_id}", {
      params: { path: { note_id: "n1" } },
    });
    expect(api.DELETE.mock.results[1]?.type).toBe("return");
  });

  it("shows the delete error when the note is already gone and drops it from the list (coded 404)", async () => {
    store = [noteRow({ id: "n1", title: "Doomed", body: "to be deleted" })];
    await renderNotes();

    fireEvent.click(await screen.findByTestId("note-card-n1"));
    fireEvent.click(await screen.findByRole("button", { name: catalogText(de, "notes.delete") }));
    expect(await screen.findByRole("alertdialog")).toBeTruthy();

    api.DELETE.mockImplementationOnce(
      strictReply(
        reply.delete("/api/notes/{note_id}", 404, {
          detail: { code: "not-found", detail: "note not found" },
        }),
        { params: { path: { note_id: "n1" } } },
      ),
    );
    // The note is already absent on the server: the post-write refetch
    // answers an empty list, never the stale row.
    store = [];
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "notes.deleteConfirm") }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(catalogText(de, "notes.deleteError"));
    expect(alert.textContent).not.toContain("note not found");
    expect(screen.getByRole("alertdialog")).toBeTruthy();
    expect(await screen.findByText(catalogText(de, "notes.emptyTitle"))).toBeTruthy();
    expect(screen.queryByTestId("note-card-n1")).toBeNull();
    expect(api.DELETE).toHaveBeenNthCalledWith(1, "/api/notes/{note_id}", {
      params: { path: { note_id: "n1" } },
    });
    const answered = api.DELETE.mock.results[0]?.value as { response?: Response } | undefined;
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect(answered?.response?.status).toBe(404);
  });

  it("applies a queued select against the settled row, not the placeholder (review low)", async () => {
    store = [
      noteRow({ id: "n1", body: "first body" }),
      noteRow({ id: "n2", body: "second body" }),
    ];
    await renderNotes();
    const body = (await screen.findByLabelText(
      catalogText(de, "notes.bodyLabel"),
    )) as HTMLTextAreaElement;
    await waitFor(() => expect(body.value).toBe("first body"));

    holdNextGet = true;
    fireEvent.change(screen.getByTestId("notes-search"), { target: { value: "body" } });
    fireEvent.click(screen.getByTestId("note-card-n2"));
    // The server moved while the click was queued.
    store[1] = { ...store[1]!, body: "second body, revised", updated_at: "2026-11-15T10:00:00Z" };
    releaseHeldGet?.();

    await waitFor(() => expect(body.value).toBe("second body, revised"));
  });
});