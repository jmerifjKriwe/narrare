// @vitest-environment jsdom
/**
 * The lore dock's passage dialogs (#1312) — the picker that attaches one
 * library passage to the targeted scene and the detach confirm that
 * removes only the link. Pins written before the shell retired onto the
 * shared Dialog (Issue #1397 Task 8): the picker's exact panel/scrim/
 * heading/cross faces, landing on the search field, the busy hold
 * (Escape speaks the refusal, the scrim and the cross wait), the detach
 * confirm's alertdialog faces with the safe answer focused, a scrim
 * press that is never an answer, and every close returning focus to the
 * opener. The picker had no beside suite before this file.
 */
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

// Full-suite load: see WorkspacePage.test.tsx.
configure({ asyncUtilTimeout: 5000 });
import { QueryClientProvider } from "@tanstack/react-query";
import { useCallback, useState, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import type { Chunk, KnowledgeDocument, ScenePassage } from "@shell/lib/api/client";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de } from "@shell/lib/test/catalogs";

import { DetachPassageDialog, PassagePickerDialog } from "./passageDialogs";

const api = apiMock();

const DOCUMENT: KnowledgeDocument = {
  id: "doc-1",
  title: "Field Notes",
  byte_size: 1234,
  chunk_count: 2,
  stale: false,
  created_at: "2026-11-18T10:00:00Z",
};

const CHUNK: Chunk = {
  id: "chunk-1",
  document_id: "doc-1",
  position: 0,
  text: "Ein langer Abschnitt über das Signal der Forschungsstation.",
  created_at: "2026-11-18T10:00:00Z",
};

const PASSAGE: ScenePassage = {
  id: "sp-1",
  scene_id: "s1",
  chunk_id: "chunk-1",
  document_id: "doc-1",
  document_title: "Field Notes",
  text: "Ein langer Abschnitt über das Signal der Forschungsstation.",
  chunk_position: 0,
  position: 0,
  included: true,
};

/** The opener the dialogs return focus to — the harness owns the open
 *  state the page owns, so a close unmounts the dialog and the return
 *  rides the unmount as it does in the page. */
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

function renderPicker(onCloseSpy?: () => void) {
  const onClose = vi.fn(() => onCloseSpy?.());
  renderWithOpener((openerId, close) => (
    <PassagePickerDialog
      sceneId="s1"
      attachedChunkIds={[]}
      openerId={openerId}
      onClose={() => {
        onClose();
        close();
      }}
    />
  ));
  return onClose;
}

function renderDetach() {
  const onClose = vi.fn();
  renderWithOpener((openerId, close) => (
    <DetachPassageDialog
      sceneId="s1"
      sceneLabel="Szene 1"
      passage={PASSAGE}
      openerId={openerId}
      onClose={() => {
        onClose();
        close();
      }}
    />
  ));
  return onClose;
}

beforeEach(() => {
  applyLocale("de");
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/knowledge/documents") return reply.get(path, 200, [DOCUMENT]);
    if (path === "/api/knowledge/documents/{document_id}/chunks") return reply.get(path, 200, [CHUNK]);
    throw new Error(`unexpected GET: ${path}`);
  });
  api.POST.mockImplementation(
    strictReply(reply.post("/api/writing/scenes/{scene_id}/passages", 201, PASSAGE), {
      params: { path: { scene_id: "s1" } },
      body: { chunk_id: "chunk-1" },
    }),
  );
  api.DELETE.mockImplementation(
    strictReply(reply.delete("/api/writing/scenes/{scene_id}/passages/{passage_id}", 204, undefined), {
      params: { path: { scene_id: "s1", passage_id: "sp-1" } },
    }),
  );
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.clearAllMocks();
});

describe("the passage picker", () => {
  it("carries its exact faces — panel, scrim, serif heading, held-capable cross — and lands on the search field", async () => {
    renderPicker();
    const dialog = screen.getByRole("dialog");
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    // Task 8 sanctioned delta (§3(e)): panel and scrim gain
    // overscroll-behavior: contain — the picker panel string carries it
    // spelled out; every other string is byte-identical.
    expect(dialog.className).toBe(
      "max-h-[85vh] w-full max-w-lg space-y-3 overflow-y-auto rounded-[var(--radius-control)] border border-border bg-panel p-5 shadow-overlay [overscroll-behavior:contain]",
    );
    const scrim = dialog.parentElement as HTMLElement;
    expect(scrim.className).toBe(
      "fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4 backdrop-blur-[1px] [overscroll-behavior:contain]",
    );
    expect(scrim.getAttribute("role")).toBe("presentation");

    const heading = within(dialog).getByRole("heading", { name: catalogText(de, "writing.loreDock.pickPassageTitle") });
    expect(heading.className).toBe("[font-family:var(--font-serif)] text-body font-semibold text-foreground");
    expect(dialog.getAttribute("aria-labelledby")).toBe(heading.id);
    expect(dialog.getAttribute("aria-describedby")).toBeNull();

    // Pristine cross: the bespoke h-6 face, enabled.
    const cross = within(dialog).getByRole("button", { name: catalogText(de, "writing.workspace.crud.close") });
    expect(cross.className.trim()).toBe(
      "flex h-6 w-6 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:text-foreground focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus",
    );
    expect((cross as HTMLButtonElement).disabled).toBe(false);

    // Landing: the search field owns the opening focus.
    const search = screen.getByLabelText(catalogText(de, "writing.loreDock.passageSearchLabel"));
    expect(document.activeElement).toBe(search);
    // The browse shelf answers from the documents read.
    expect(await screen.findByRole("button", { name: DOCUMENT.title })).toBeTruthy();
  });

  it("Escape and the scrim close while pristine — and focus returns to the opener", async () => {
    const onClose = renderPicker();
    await screen.findByRole("button", { name: DOCUMENT.title });
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(document.activeElement).toBe(screen.getByRole("button", { name: "opener" }));
    });
    expect(onClose).toHaveBeenCalledTimes(1);

    cleanup();
    const onClose2 = renderPicker();
    const dialog = screen.getByRole("dialog");
    fireEvent.mouseDown(dialog.parentElement as HTMLElement);
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(document.activeElement).toBe(screen.getByRole("button", { name: "opener" }));
    });
    expect(onClose2).toHaveBeenCalledTimes(1);
  });

  it("busy holds every close path — Escape speaks the refusal, the scrim waits, the cross is held", async () => {
    const attachAnswer = reply.post("/api/writing/scenes/{scene_id}/passages", 201, PASSAGE);
    const strictAttach = strictReply(attachAnswer, {
      params: { path: { scene_id: "s1" } },
      body: { chunk_id: "chunk-1" },
    });
    let settleAttach: () => void = () => {};
    api.POST.mockImplementationOnce((path: string, init?: unknown) => {
      const answer = strictAttach(path, init);
      return new Promise((resolve) => {
        settleAttach = () => resolve(answer);
      });
    });
    const onClose = renderPicker();
    // Browse to the document and attach its chunk — the write runs.
    fireEvent.click(await screen.findByRole("button", { name: DOCUMENT.title }));
    const row = await screen.findByTestId("passage-chunk");
    fireEvent.click(within(row).getByRole("button", { name: catalogText(de, "writing.loreDock.attachSource") }));
    await waitFor(() =>
      expect(
        (screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.close") }) as HTMLButtonElement).disabled,
      ).toBe(true),
    );

    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(screen.getByTestId("modal-hold").textContent).toBe(catalogText(de, "shell.modal.busyHold"));

    fireEvent.mouseDown(screen.getByRole("dialog").parentElement as HTMLElement);
    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(onClose).not.toHaveBeenCalled();

    const cross = screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.close") });
    expect(cross.className.trim()).toBe(
      "flex h-6 w-6 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:text-foreground focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus cursor-not-allowed opacity-50",
    );
    expect(api.POST).toHaveBeenCalledWith("/api/writing/scenes/{scene_id}/passages", {
      params: { path: { scene_id: "s1" } },
      body: { chunk_id: "chunk-1" },
    });

    settleAttach();
    // A close that rides a settled mutation is not a sync commit: React
    // removes the dialog in one task and runs the passive cleanup that
    // returns focus in the next.
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(document.activeElement).toBe(screen.getByRole("button", { name: "opener" }));
    });
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const attachDelivered = await (api.POST.mock.results[0]?.value as Promise<{ response: Response }>);
    expect(attachDelivered).toBe(attachAnswer);
    expect(attachDelivered.response.status).toBe(201);
  });
});

describe("the detach confirm", () => {
  it("is an alertdialog with its exact faces — labelled and described, no cross, the safe answer focused", () => {
    renderDetach();
    const dialog = screen.getByRole("alertdialog");
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    expect(dialog.className).toBe(
      "w-full max-w-xs space-y-2.5 rounded-[var(--radius-control)] border border-border bg-panel p-4 text-center shadow-overlay [overscroll-behavior:contain]",
    );
    const scrim = dialog.parentElement as HTMLElement;
    expect(scrim.className).toBe(
      "fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4 backdrop-blur-[1px] [overscroll-behavior:contain]",
    );

    const heading = within(dialog).getByRole("heading", { name: catalogText(de, "writing.loreDock.passageDetachTitle") });
    expect(heading.className).toBe("[font-family:var(--font-serif)] text-body font-semibold text-foreground");
    expect(dialog.getAttribute("aria-labelledby")).toBe(heading.id);
    const body = document.getElementById(dialog.getAttribute("aria-describedby") as string);
    expect(body?.textContent).toBe(
      catalogText(de, "writing.loreDock.passageDetachBody")
        .replace("{title}", PASSAGE.document_title)
        .replace("{scene}", "Szene 1"),
    );
    expect(body?.className).toBe("mt-0.5 text-meta leading-snug text-muted");

    // No cross stands — the two named answers alone, landing on Abbrechen.
    const buttons = within(dialog).getAllByRole("button");
    expect(buttons.map((b) => b.textContent)).toEqual([
      catalogText(de, "writing.workspace.crud.cancel"),
      catalogText(de, "writing.loreDock.passageDetachConfirm"),
    ]);
    expect(document.activeElement).toBe(buttons[0]);
    // The bespoke door faces verbatim (no busy-label swap exists here).
    // Trimmed: the bespoke template leaves a trailing space while enabled.
    expect(buttons[0]!.className.trim()).toBe(
      "rounded-[var(--radius-sm)] bg-primary px-3 py-1.5 text-meta font-medium text-primary-foreground shadow-card transition-[opacity] hover:opacity-95 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus",
    );
    expect(buttons[1]!.className.trim()).toBe(
      "inline-flex items-center gap-1.5 rounded-[var(--radius-sm)] border border-danger/40 px-2.5 py-1.5 text-meta font-medium text-danger transition-colors hover:bg-danger/10 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus",
    );
  });

  it("the scrim is no answer — pristine and busy alike; Escape cancels pristine, speaks while busy", async () => {
    const onClose = renderDetach();
    const dialog = screen.getByRole("alertdialog");
    fireEvent.mouseDown(dialog.parentElement as HTMLElement);
    expect(screen.getByRole("alertdialog")).toBeTruthy();
    expect(onClose).not.toHaveBeenCalled();

    // Run the detach and hold it: Escape now speaks the busy refusal,
    // the confirm door keeps its word (no label swap) beside its spinner.
    const detachAnswer = reply.delete("/api/writing/scenes/{scene_id}/passages/{passage_id}", 204, undefined);
    const strictDetach = strictReply(detachAnswer, {
      params: { path: { scene_id: "s1", passage_id: "sp-1" } },
    });
    let settleDetach: () => void = () => {};
    api.DELETE.mockImplementationOnce((path: string, init?: unknown) => {
      const answer = strictDetach(path, init);
      return new Promise((resolve) => {
        settleDetach = () => resolve(answer);
      });
    });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.loreDock.passageDetachConfirm") }));
    const busyConfirm = await screen.findByRole("button", { name: catalogText(de, "writing.loreDock.passageDetachConfirm") });
    expect((busyConfirm as HTMLButtonElement).disabled).toBe(true);
    expect(busyConfirm.querySelector(".animate-spin")).not.toBeNull();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.getByRole("alertdialog")).toBeTruthy();
    expect(screen.getByTestId("modal-hold").textContent).toBe(catalogText(de, "shell.modal.busyHold"));
    expect(onClose).not.toHaveBeenCalled();
    expect(api.DELETE).toHaveBeenCalledWith(
      "/api/writing/scenes/{scene_id}/passages/{passage_id}",
      { params: { path: { scene_id: "s1", passage_id: "sp-1" } } },
    );

    settleDetach();
    // A close that rides a settled mutation is not a sync commit: React
    // removes the dialog in one task and runs the passive cleanup that
    // returns focus in the next.
    await waitFor(() => {
      expect(screen.queryByRole("alertdialog")).toBeNull();
      expect(document.activeElement).toBe(screen.getByRole("button", { name: "opener" }));
    });
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    const detachDelivered = await (api.DELETE.mock.results[0]?.value as Promise<{ response: Response }>);
    expect(detachDelivered).toBe(detachAnswer);
    expect(detachDelivered.response.status).toBe(204);
  });

  it("Escape pristine cancels and returns focus to the opener", async () => {
    const onClose = renderDetach();
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => {
      expect(screen.queryByRole("alertdialog")).toBeNull();
      expect(document.activeElement).toBe(screen.getByRole("button", { name: "opener" }));
    });
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
