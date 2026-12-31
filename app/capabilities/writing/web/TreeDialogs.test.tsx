// @vitest-environment jsdom
/**
 * The tree's dialogs (W4 Task 13): the rename/metadata edit and the delete
 * confirm, on the modal discipline the workspace already speaks
 * (NewBookDialog's form weight, LeaveGuardDialog's destructive calm). The
 * edit dialog carries the chapter's title alone or the scene's three
 * fields — the labels present-and-nullable (an empty input clears to null,
 * the honest unset) — and the dirty-state rule: typed changes hold the
 * scrim/Escape/cross, only Abbrechen and Speichern answer. The delete
 * confirm names the loss before it happens: the chapter's cascade with its
 * scene count, the scene's words with the chapter remaining (D16). Focus
 * returns to the opener on every close.
 */
import { cleanup, configure, fireEvent, render, screen, waitFor } from "@testing-library/react";

// Full-suite load: see WorkspacePage.test.tsx.
configure({ asyncUtilTimeout: 5000 });
import { QueryClientProvider } from "@tanstack/react-query";
import { useCallback, useState, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import type { Chapter, Scene } from "@shell/lib/api/client";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de } from "@shell/lib/test/catalogs";

import { DeleteTreeDialog, TreeEditDialog } from "./TreeDialogs";
import type { SceneEntry } from "./workspace";

const api = apiMock();

const CHAPTER: Chapter = {
  id: "c1",
  novel_id: "n1",
  title: "Ghost in the Machine",
  position: 0,
  scene_count: 2,
  target_words: null,
  word_count: 765,
  created_at: "2026-11-01T10:00:00Z",
  updated_at: "2026-11-12T10:00:00Z",
};

const SCENE: Scene = {
  id: "s1",
  chapter_id: "c1",
  title: "Das Signal im Permafrost",
  body: "Prosa.",
  setting: "Forschungsstation 7",
  story_time: "27. Oktober 2094, 03:14 UTC",
  position: 2,
  word_count: 1,
  body_version: "v-s1",
  created_at: "2026-11-01T10:00:00Z",
  updated_at: "2026-11-14T09:30:00Z",
};

const ENTRY: SceneEntry = { scene: SCENE, chapter: CHAPTER };

/** The opener the dialogs return focus to — a real button in the harness.
 *  The harness owns the open state the page owns: a close unmounts the
 *  dialog, so the focus return rides the unmount as it does in the page. */
function renderWithOpener(makeUi: (openerId: string, onClose: () => void) => ReactNode) {
  function Harness() {
    const [open, setOpen] = useState(true);
    const close = useCallback(() => setOpen(false), []);
    return (
      <QueryClientProvider client={queryClient}>
        <div>
          <button type="button" id="opener">
            opener
          </button>
          {open && makeUi("opener", close)}
        </div>
      </QueryClientProvider>
    );
  }
  return render(<Harness />);
}

beforeEach(() => {
  applyLocale("de");
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.clearAllMocks();
});

describe("the chapter rename dialog", () => {
  function renderDialog(overrides: { onClose?: () => void } = {}) {
    const onClose = overrides.onClose ?? vi.fn();
    renderWithOpener((openerId, close) => (
      <TreeEditDialog
        novelId="n1"
        target={{ kind: "chapter", chapter: CHAPTER }}
        openerId={openerId}
        onClose={() => {
          onClose();
          close();
        }}
      />
    ));
    return onClose;
  }

  it("carries the stored title — not the placeholder — and focuses the field", () => {
    renderDialog();
    expect(screen.getByRole("dialog").getAttribute("aria-modal")).toBe("true");
    expect(
      screen.getByRole("heading", { name: catalogText(de, "writing.workspace.crud.editChapterTitle") }),
    ).toBeTruthy();
    const input = screen.getByRole("textbox", { name: catalogText(de, "writing.workspace.crud.titleLabel") });
    expect((input as HTMLInputElement).value).toBe("Ghost in the Machine");
    expect(document.activeElement).toBe(input);
    // A chapter carries the title alone — no scene labels invented.
    expect(screen.queryByRole("textbox", { name: catalogText(de, "writing.workspace.crud.settingLabel") })).toBeNull();
  });

  it("saves the trimmed title and closes", async () => {
    api.PUT.mockImplementation(
      strictReply(reply.put("/api/writing/chapters/{chapter_id}", 200, CHAPTER), {
        params: { path: { chapter_id: "c1" } },
        body: { title: "Neuer Name" },
      }),
    );
    const onClose = renderDialog();
    const input = screen.getByRole("textbox", { name: catalogText(de, "writing.workspace.crud.titleLabel") });
    fireEvent.change(input, { target: { value: "  Neuer Name  " } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
    expect(api.PUT).toHaveBeenCalledWith("/api/writing/chapters/{chapter_id}", {
      params: { path: { chapter_id: "c1" } },
      body: { title: "Neuer Name" },
    });
  });

  it("an empty title is the honest unnamed — the placeholder a rendering", async () => {
    api.PUT.mockImplementation(
      strictReply(reply.put("/api/writing/chapters/{chapter_id}", 200, CHAPTER), {
        params: { path: { chapter_id: "c1" } },
        body: { title: "" },
      }),
    );
    renderDialog();
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "   " } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
    expect(api.PUT.mock.calls[0]![1].body).toEqual({ title: "" });
  });

  it("a refusal keeps the dialog and the answer, names the loss-free error, retries", async () => {
    api.PUT.mockImplementationOnce(
      strictReply(reply.put("/api/writing/chapters/{chapter_id}", 422, { detail: "refused" }), {
        params: { path: { chapter_id: "c1" } },
        body: { title: "Ghost in the Machine" },
      }),
    );
    const onClose = renderDialog();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByText(catalogText(de, "writing.workspace.crud.error"))).toBeTruthy();
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(422);
    expect(onClose).not.toHaveBeenCalled();
    // The retry re-runs the very ask.
    api.PUT.mockImplementationOnce(
      strictReply(reply.put("/api/writing/chapters/{chapter_id}", 200, CHAPTER), {
        params: { path: { chapter_id: "c1" } },
        body: { title: "Ghost in the Machine" },
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.shelf.error.retry") }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(api.PUT.mock.results[1]?.type).toBe("return");
    expect((api.PUT.mock.results[1]!.value as { response: Response }).response.status).toBe(200);
    expect(api.PUT).toHaveBeenCalledTimes(2);
    expect(api.PUT).toHaveBeenNthCalledWith(1, "/api/writing/chapters/{chapter_id}", {
      params: { path: { chapter_id: "c1" } },
      body: { title: "Ghost in the Machine" },
    });
    expect(api.PUT).toHaveBeenNthCalledWith(2, "/api/writing/chapters/{chapter_id}", {
      params: { path: { chapter_id: "c1" } },
      body: { title: "Ghost in the Machine" },
    });
  });

  it("Escape, Abbrechen and the cross close and return focus to the opener", () => {
    const onClose = renderDialog();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(document.activeElement?.id).toBe("opener");
    cleanup();
    renderDialog();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.cancel") }));
    expect(onClose).toHaveBeenCalledTimes(1);
    cleanup();
    renderDialog();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.close") }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("a busy dialog holds against Escape and the cancel", async () => {
    let release: (() => void) | undefined;
    const strict = strictReply(reply.put("/api/writing/chapters/{chapter_id}", 200, CHAPTER), {
      params: { path: { chapter_id: "c1" } },
      body: { title: "Ghost in the Machine" },
    });
    api.PUT.mockImplementation((path: string, init?: unknown) => {
      const answer = strict(path, init);
      return new Promise((resolve) => {
        release = () => resolve(answer);
      });
    });
    const onClose = renderDialog();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.cancel") }).hasAttribute("disabled")).toBe(true),
    );
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).not.toHaveBeenCalled();
    // The hold is spoken, not swallowed (#1024).
    expect(screen.getByTestId("modal-hold").textContent).toBe(catalogText(de, "shell.modal.busyHold"));
    release?.();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect(
      (await (api.PUT.mock.results[0]!.value as Promise<{ response: Response }>)).response.status,
    ).toBe(200);
    expect(api.PUT).toHaveBeenCalledWith("/api/writing/chapters/{chapter_id}", {
      params: { path: { chapter_id: "c1" } },
      body: { title: "Ghost in the Machine" },
    });
  });
});

describe("the scene edit dialog — title, setting, story_time", () => {
  function renderDialog(scene: Scene = SCENE) {
    const onClose = vi.fn();
    renderWithOpener((openerId, close) => (
      <TreeEditDialog
        novelId="n1"
        target={{ kind: "scene", entry: { scene, chapter: CHAPTER } }}
        openerId={openerId}
        onClose={() => {
          onClose();
          close();
        }}
      />
    ));
    return onClose;
  }

  it("carries all three fields with their stored values — unset labels read empty", () => {
    renderDialog({ ...SCENE, setting: null, story_time: null });
    expect(
      screen.getByRole("heading", { name: catalogText(de, "writing.workspace.crud.editSceneTitle") }),
    ).toBeTruthy();
    expect((screen.getByRole("textbox", { name: catalogText(de, "writing.workspace.crud.titleLabel") }) as HTMLInputElement).value).toBe(
      "Das Signal im Permafrost",
    );
    expect((screen.getByRole("textbox", { name: catalogText(de, "writing.workspace.crud.settingLabel") }) as HTMLInputElement).value).toBe("");
    expect((screen.getByRole("textbox", { name: catalogText(de, "writing.workspace.crud.storyTimeLabel") }) as HTMLInputElement).value).toBe("");
    expect(screen.getByText(catalogText(de, "writing.workspace.crud.labelsHint"))).toBeTruthy();
  });

  it("saves the three fields — an empty label clears to null (present-and-nullable)", async () => {
    api.PUT.mockImplementation(
      strictReply(reply.put("/api/writing/scenes/{scene_id}", 200, SCENE), {
        params: { path: { scene_id: "s1" } },
        body: { title: "Neuer Titel", setting: null, story_time: "Dritte Stunde" },
      }),
    );
    const onClose = renderDialog();
    fireEvent.change(screen.getByRole("textbox", { name: catalogText(de, "writing.workspace.crud.titleLabel") }), {
      target: { value: "Neuer Titel" },
    });
    fireEvent.change(screen.getByRole("textbox", { name: catalogText(de, "writing.workspace.crud.settingLabel") }), {
      target: { value: "  " },
    });
    fireEvent.change(screen.getByRole("textbox", { name: catalogText(de, "writing.workspace.crud.storyTimeLabel") }), {
      target: { value: " Dritte Stunde " },
    });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
    expect(api.PUT).toHaveBeenCalledWith("/api/writing/scenes/{scene_id}", {
      params: { path: { scene_id: "s1" } },
      body: { title: "Neuer Titel", setting: null, story_time: "Dritte Stunde" },
    });
  });

  it("never carries the body — the autosave owns the prose", async () => {
    api.PUT.mockImplementation(
      strictReply(reply.put("/api/writing/scenes/{scene_id}", 200, SCENE), {
        params: { path: { scene_id: "s1" } },
        body: {
          title: "Das Signal im Permafrost",
          setting: "Forschungsstation 7",
          story_time: "27. Oktober 2094, 03:14 UTC",
        },
      }),
    );
    renderDialog();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
    expect(api.PUT.mock.calls[0]![1].body).not.toHaveProperty("body");
  });
});

describe("the dirty-state rule — typed changes hold the silent paths", () => {
  /** The chapter shape (one field) on the stateful harness: a close
   *  unmounts the dialog, as the page's own state does. */
  function renderChapter() {
    const onClose = vi.fn();
    renderWithOpener((openerId, close) => (
      <TreeEditDialog
        novelId="n1"
        target={{ kind: "chapter", chapter: CHAPTER }}
        openerId={openerId}
        onClose={() => {
          onClose();
          close();
        }}
      />
    ));
    return onClose;
  }

  function typeTitle(value: string) {
    fireEvent.change(screen.getByRole("textbox", { name: catalogText(de, "writing.workspace.crud.titleLabel") }), {
      target: { value },
    });
  }

  function pressScrim() {
    fireEvent.mouseDown(screen.getByRole("dialog").parentElement as Element);
  }

  it("pristine: the scrim closes — no typed change stands to lose", () => {
    const onClose = renderChapter();
    // The scrim is the dismissal surface, not a control of its own.
    const scrim = screen.getByRole("dialog").parentElement as HTMLElement;
    expect(scrim.className).toContain("bg-scrim");
    expect(scrim.getAttribute("role")).toBe("presentation");
    pressScrim();
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("pristine: Escape closes", () => {
    const onClose = renderChapter();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("dirty: the scrim holds — a press outside is not an answer", () => {
    const onClose = renderChapter();
    typeTitle("Ein neuer Name");
    pressScrim();
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(
      (screen.getByRole("textbox", { name: catalogText(de, "writing.workspace.crud.titleLabel") }) as HTMLInputElement).value,
    ).toBe("Ein neuer Name");
  });

  it("dirty: Escape holds and names why — only the named answers leave (#1024)", () => {
    const onClose = renderChapter();
    typeTitle("Ein neuer Name");
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeTruthy();
    // The silent no-op is gone: the dialog's own live region speaks the hold.
    expect(screen.getByTestId("modal-hold").textContent).toBe(catalogText(de, "shell.modal.dirtyHold"));
  });

  it("dirty: the cross is honestly unavailable — Abbrechen and Speichern alone answer", () => {
    const onClose = renderChapter();
    typeTitle("Ein neuer Name");
    const cross = screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.close") });
    expect(cross.hasAttribute("disabled")).toBe(true);
    fireEvent.click(cross);
    expect(onClose).not.toHaveBeenCalled();
    // Abbrechen is the deliberate discard — it answers with edits standing.
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.cancel") }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("a field returned to its stored value is pristine again — the rule compares, not latches", () => {
    const onClose = renderChapter();
    typeTitle("Ein neuer Name");
    typeTitle("Ghost in the Machine");
    pressScrim();
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("the scene shape: any field counts — a label alone holds Escape", () => {
    const onClose = vi.fn();
    renderWithOpener((openerId, close) => (
      <TreeEditDialog
        novelId="n1"
        target={{ kind: "scene", entry: ENTRY }}
        openerId={openerId}
        onClose={() => {
          onClose();
          close();
        }}
      />
    ));
    fireEvent.change(screen.getByRole("textbox", { name: catalogText(de, "writing.workspace.crud.settingLabel") }), {
      target: { value: "Hafen bei Nacht" },
    });
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).not.toHaveBeenCalled();
    pressScrim();
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeTruthy();
  });
});

describe("Task 8 pins: the tree dialogs' faces (written pre-swap)", () => {
  it("edit: exact panel/scrim/serif heading/cross strings; dirty adds the held suffix", () => {
    renderWithOpener((openerId, onClose) => (
      <TreeEditDialog novelId="n1" target={{ kind: "chapter", chapter: CHAPTER }} openerId={openerId} onClose={onClose} />
    ));
    const dialog = screen.getByRole("dialog");
    // Task 8 sanctioned deltas: §3(e) overscroll on panel/scrim and the
    // §3(a) shared-Button footer pair at sm (below); all else identical.
    expect(dialog.className).toBe(
      "w-full max-w-sm space-y-3 rounded-[var(--radius-control)] border border-border bg-panel p-5 shadow-overlay [overscroll-behavior:contain]",
    );
    const scrim = dialog.parentElement as HTMLElement;
    expect(scrim.className).toBe(
      "fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4 backdrop-blur-[1px] [overscroll-behavior:contain]",
    );
    const heading = screen.getByRole("heading", { name: catalogText(de, "writing.workspace.crud.editChapterTitle") });
    expect(heading.className).toBe("[font-family:var(--font-serif)] text-body font-semibold text-foreground");
    expect(dialog.getAttribute("aria-labelledby")).toBe(heading.id);

    const cross = screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.close") });
    expect(cross.className.trim()).toBe(
      "rounded-[var(--radius-sm)] p-0.5 text-muted transition-colors hover:text-foreground focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus",
    );
    // The footer pair at the shared Button sm rung (measured bespoke row
    // 31.04px -> h-8 32px, §3(a)): labels and gating unchanged.
    expect(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.cancel") }).className.trim()).toBe(
      "inline-flex items-center justify-center gap-1.5 rounded-[var(--radius-control)] transition-colors disabled:cursor-not-allowed disabled:opacity-60 border border-border bg-card text-foreground hover:bg-soft h-8 px-3 text-meta focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus",
    );
    expect(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }).className.trim()).toBe(
      "inline-flex items-center justify-center gap-1.5 rounded-[var(--radius-control)] transition-colors disabled:cursor-not-allowed disabled:opacity-60 bg-primary font-semibold text-primary-foreground hover:bg-primary/90 h-8 px-3 text-meta focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus",
    );

    fireEvent.change(screen.getByRole("textbox", { name: catalogText(de, "writing.workspace.crud.titleLabel") }), {
      target: { value: "Anders" },
    });
    const held = screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.close") }) as HTMLButtonElement;
    expect(held.disabled).toBe(true);
    expect(held.className.trim()).toBe(
      "rounded-[var(--radius-sm)] p-0.5 text-muted transition-colors hover:text-foreground focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus cursor-not-allowed opacity-50",
    );
  });

  it("delete: exact panel, roundel, heading/body wiring; bespoke doors verbatim", () => {
    renderWithOpener((openerId, onClose) => (
      <DeleteTreeDialog
        novelId="n1"
        target={{ kind: "chapter", chapter: CHAPTER }}
        openerId={openerId}
        onClose={onClose}
        onDeleted={() => {}}
      />
    ));
    const dialog = screen.getByRole("alertdialog");
    expect(dialog.className).toBe(
      "w-full max-w-xs space-y-2.5 rounded-[var(--radius-control)] border border-border bg-panel p-4 text-center shadow-overlay [overscroll-behavior:contain]",
    );
    expect((dialog.parentElement as HTMLElement).className).toBe(
      "fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4 backdrop-blur-[1px] [overscroll-behavior:contain]",
    );
    const heading = screen.getByRole("heading", { name: catalogText(de, "writing.workspace.crud.deleteChapterTitle") });
    expect(heading.className).toBe("[font-family:var(--font-serif)] text-body font-semibold text-foreground");
    expect(dialog.getAttribute("aria-labelledby")).toBe(heading.id);
    const body = document.getElementById(dialog.getAttribute("aria-describedby") as string);
    expect(body?.className).toBe("mt-0.5 text-meta leading-snug text-muted");

    // Footer pair at sm (§3(a)): the safe answer keeps its primary face,
    // the destructive answer the destructive variant (bespoke border and
    // weight follow the variant).
    expect(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.cancel") }).className.trim()).toBe(
      "inline-flex items-center justify-center gap-1.5 rounded-[var(--radius-control)] transition-colors disabled:cursor-not-allowed disabled:opacity-60 bg-primary font-semibold text-primary-foreground hover:bg-primary/90 h-8 px-3 text-meta focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus",
    );
    expect(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.deleteConfirm") }).className.trim()).toBe(
      "inline-flex items-center justify-center gap-1.5 rounded-[var(--radius-control)] transition-colors disabled:cursor-not-allowed disabled:opacity-60 border border-danger text-danger hover:bg-danger/10 h-8 px-3 text-meta focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus",
    );
  });
});

describe("the delete confirm — the loss named before it happens", () => {
  function renderChapterDialog(chapter: Chapter = CHAPTER, onDeleted = vi.fn()) {
    const onClose = vi.fn();
    renderWithOpener((openerId, close) => (
      <DeleteTreeDialog
        novelId="n1"
        target={{ kind: "chapter", chapter }}
        openerId={openerId}
        onClose={() => {
          onClose();
          close();
        }}
        onDeleted={onDeleted}
      />
    ));
    return { onClose, onDeleted };
  }

  it("names the chapter and its cascade — the plural scene count, the zero honest", () => {
    renderChapterDialog();
    const dialog = screen.getByRole("alertdialog");
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    expect(
      screen.getByRole("heading", { name: catalogText(de, "writing.workspace.crud.deleteChapterTitle") }),
    ).toBeTruthy();
    expect(screen.getByText("«Ghost in the Machine» wird mit 2 Szenen endgültig gelöscht.")).toBeTruthy();
    cleanup();
    renderChapterDialog({ ...CHAPTER, scene_count: 1 });
    expect(screen.getByText("«Ghost in the Machine» wird mit 1 Szene endgültig gelöscht.")).toBeTruthy();
    cleanup();
    renderChapterDialog({ ...CHAPTER, scene_count: 0 });
    expect(screen.getByText("«Ghost in the Machine» wird endgültig gelöscht.")).toBeTruthy();
  });

  it("focus lands on the safe answer; Escape cancels without a write", () => {
    const { onClose } = renderChapterDialog();
    const cancel = screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.cancel") });
    expect(document.activeElement).toBe(cancel);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(api.DELETE).not.toHaveBeenCalled();
    expect(document.activeElement?.id).toBe("opener");
  });

  it("the consequence rides the delete control — the drafted second step", () => {
    renderChapterDialog();
    const confirm = screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.deleteConfirm") });
    expect(confirm.getAttribute("title")).toBe(catalogText(de, "writing.workspace.crud.deleteChapterNote"));
  });

  it("confirming deletes, tells the page and closes", async () => {
    api.DELETE.mockImplementation(
      strictReply(reply.delete("/api/writing/chapters/{chapter_id}", 204, undefined), {
        params: { path: { chapter_id: "c1" } },
      }),
    );
    const { onClose, onDeleted } = renderChapterDialog();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.deleteConfirm") }));
    await waitFor(() => {
      expect(screen.queryByRole("alertdialog")).toBeNull();
      expect(onClose).toHaveBeenCalledTimes(1);
    });
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(204);
    expect(api.DELETE).toHaveBeenCalledWith("/api/writing/chapters/{chapter_id}", {
      params: { path: { chapter_id: "c1" } },
    });
    expect(onDeleted).toHaveBeenCalledTimes(1);
  });

  it("a refusal keeps the confirm open with the loss-free error and a retry", async () => {
    api.DELETE.mockImplementationOnce(
      strictReply(reply.delete("/api/writing/chapters/{chapter_id}", 404, { detail: "not found" }), {
        params: { path: { chapter_id: "c1" } },
      }),
    );
    const { onClose, onDeleted } = renderChapterDialog();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.deleteConfirm") }));
    expect(await screen.findByText(catalogText(de, "writing.workspace.crud.deleteError"))).toBeTruthy();
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(404);
    expect(onClose).not.toHaveBeenCalled();
    expect(onDeleted).not.toHaveBeenCalled();
    api.DELETE.mockImplementationOnce(
      strictReply(reply.delete("/api/writing/chapters/{chapter_id}", 204, undefined), {
        params: { path: { chapter_id: "c1" } },
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.shelf.error.retry") }));
    await waitFor(() => {
      expect(onDeleted).toHaveBeenCalledTimes(1);
      expect(screen.queryByRole("alertdialog")).toBeNull();
    });
    expect(api.DELETE.mock.results[1]?.type).toBe("return");
    expect((api.DELETE.mock.results[1]!.value as { response: Response }).response.status).toBe(204);
    expect(api.DELETE).toHaveBeenNthCalledWith(1, "/api/writing/chapters/{chapter_id}", {
      params: { path: { chapter_id: "c1" } },
    });
    expect(api.DELETE).toHaveBeenNthCalledWith(2, "/api/writing/chapters/{chapter_id}", {
      params: { path: { chapter_id: "c1" } },
    });
  });

  it("the scrim does not discard the question — only the named answers leave", () => {
    const { onClose } = renderChapterDialog();
    fireEvent.mouseDown(screen.getByRole("alertdialog").parentElement as Element);
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByRole("alertdialog")).toBeTruthy();
  });

  it("the scene confirm names the words and the chapter remaining (D16)", async () => {
    const onClose = vi.fn();
    const onDeleted = vi.fn();
    renderWithOpener((openerId, close) => (
      <DeleteTreeDialog
        novelId="n1"
        target={{ kind: "scene", entry: ENTRY }}
        openerId={openerId}
        onClose={() => {
          onClose();
          close();
        }}
        onDeleted={onDeleted}
      />
    ));
    expect(
      screen.getByRole("heading", { name: catalogText(de, "writing.workspace.crud.deleteSceneTitle") }),
    ).toBeTruthy();
    expect(
      screen.getByText("«Das Signal im Permafrost» wird endgültig gelöscht. Das Kapitel bleibt bestehen."),
    ).toBeTruthy();
    api.DELETE.mockImplementation(
      strictReply(reply.delete("/api/writing/scenes/{scene_id}", 204, undefined), {
        params: { path: { scene_id: "s1" } },
      }),
    );
    const confirm = screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.deleteConfirm") });
    expect(confirm.getAttribute("title")).toBe(catalogText(de, "writing.workspace.crud.deleteSceneNote"));
    fireEvent.click(confirm);
    await waitFor(() => {
      expect(onDeleted).toHaveBeenCalledTimes(1);
      expect(screen.queryByRole("alertdialog")).toBeNull();
    });
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(204);
    expect(api.DELETE).toHaveBeenCalledWith("/api/writing/scenes/{scene_id}", {
      params: { path: { scene_id: "s1" } },
    });
  });
});
