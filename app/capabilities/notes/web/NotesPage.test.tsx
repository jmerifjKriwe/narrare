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
import { apiMock, reply } from "@shell/lib/test/api";
import { catalogText, de } from "@shell/lib/test/catalogs";

import { NotesPage } from "./NotesPage";

const api = apiMock();
configure({ asyncUtilTimeout: 5000 });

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

function serve() {
  api.GET.mockImplementation(
    (path: string, init?: { params?: { query?: { note_type?: string; tag?: string; q?: string } } }) => {
      if (path !== "/api/notes") throw new Error(`unexpected GET: ${path}`);
      const query = init?.params?.query ?? {};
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
      return Promise.resolve(reply.get("/api/notes", 200, rows));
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
        ...(Object.hasOwn(body, "title") ? { title: body.title ?? null } : {}),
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
  const router = createRouter({
    routeTree: root.addChildren([notes]),
    history: createMemoryHistory({ initialEntries: ["/notes"] }),
  });
  await router.load();
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  applyLocale("de");
  vi.stubGlobal("navigator", { language: "de-DE", languages: ["de-DE"] });
  store = [];
  counter = 0;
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
});