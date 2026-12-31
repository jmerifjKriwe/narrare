// @vitest-environment jsdom
/**
 * The replaced-scenes dialog: import-grouped rescue entries, lazy preview
 * text with preserved paragraphs, chapter selection, restore pending and
 * error/success states, and the shared Dialog keyboard/focus contract.
 */
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

configure({ asyncUtilTimeout: 5000 });
import { QueryClientProvider } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import type { Chapter, Scene } from "@shell/lib/api/client";
import type { components } from "@shell/lib/api/schema";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de } from "@shell/lib/test/catalogs";

import { DisplacedScenesDialog } from "./DisplacedScenesDialog";

const api = apiMock();
type Entry = components["schemas"]["DisplacedSceneRead"];
type Detail = components["schemas"]["DisplacedSceneDetailRead"];

const NOVEL = "n1";
const LIST_PATH = "/api/writing/novels/{novel_id}/displaced-scenes";
const DETAIL_PATH = "/api/writing/novels/{novel_id}/displaced-scenes/{version_id}";
const RESTORE_PATH = "/api/writing/novels/{novel_id}/displaced-scenes/{version_id}/restore";

const CH1: Chapter = {
  id: "c1",
  novel_id: NOVEL,
  title: "Quelle",
  position: 0,
  scene_count: 1,
  target_words: null,
  word_count: 20,
  created_at: "2026-12-25T09:00:00Z",
  updated_at: "2026-12-25T09:30:00Z",
};
const CH2: Chapter = {
  ...CH1,
  id: "c2",
  title: "Ziel",
  position: 1,
  scene_count: 1,
  word_count: 10,
};

const ENTRY_ONE: Entry = {
  id: "v1",
  import_id: "imp-new",
  source_scene_id: "old-s1",
  title: "Erste Szene",
  chapter_id: CH1.id,
  chapter_title: "Quelle",
  position: 1,
  char_count: 35,
  content_hash: "hash-1",
  created_at: "2026-12-25T10:00:00Z",
};
const ENTRY_TWO: Entry = {
  id: "v2",
  import_id: "imp-new",
  source_scene_id: "old-s2",
  title: "Zweite Szene",
  chapter_id: CH1.id,
  chapter_title: "Quelle",
  position: 2,
  char_count: 22,
  content_hash: "hash-2",
  created_at: "2026-12-25T10:00:00Z",
};
const ENTRY_OLD: Entry = {
  id: "v3",
  import_id: "imp-old",
  source_scene_id: "old-s0",
  title: "Alte Szene",
  chapter_id: CH1.id,
  chapter_title: "Quelle",
  position: 1,
  char_count: 12,
  content_hash: "hash-3",
  created_at: "2026-12-24T10:00:00Z",
};
const ENTRIES = [ENTRY_ONE, ENTRY_TWO, ENTRY_OLD];

const DETAIL_ONE: Detail = {
  ...ENTRY_ONE,
  text: "Erster Absatz.\n\nZweiter Absatz mit Umbruch.",
};
const DETAIL_TWO: Detail = { ...ENTRY_TWO, text: "Nur ein Absatz." };
const DETAIL_OLD: Detail = { ...ENTRY_OLD, text: "Alt." };

const RESTORED: Scene = {
  id: "s-new",
  chapter_id: CH2.id,
  title: "Erste Szene",
  body: "Erster Absatz.\n\nZweiter Absatz mit Umbruch.",
  setting: null,
  story_time: null,
  position: 2,
  word_count: 7,
  body_version: "v-restored",
  created_at: "2026-12-25T11:00:00Z",
  updated_at: "2026-12-25T11:00:00Z",
};

function scriptApi() {
  api.GET.mockImplementation(
    async (
      path: string,
      init?: { params?: { path?: Record<string, string> } },
    ) => {
      if (path === LIST_PATH) return reply.get(LIST_PATH, 200, ENTRIES);
      if (path === DETAIL_PATH) {
        const versionId = init?.params?.path?.version_id;
        if (versionId === ENTRY_ONE.id) return reply.get(DETAIL_PATH, 200, DETAIL_ONE);
        if (versionId === ENTRY_TWO.id) return reply.get(DETAIL_PATH, 200, DETAIL_TWO);
        return reply.get(DETAIL_PATH, 200, DETAIL_OLD);
      }
      throw new Error(`unexpected GET: ${path}`);
    },
  );
}

function renderDialog(
  props: {
    chapters?: readonly Chapter[];
    activeChapterId?: string | null;
    onClose?: () => void;
    onRestored?: (scene: Scene) => void;
  } = {},
) {
  const onClose = props.onClose ?? vi.fn();
  const onRestored = props.onRestored ?? vi.fn();
  function Harness() {
    const [open, setOpen] = useState(true);
    const close = useCallback(() => setOpen(false), []);
    return (
      <QueryClientProvider client={queryClient}>
        <button type="button" id="opener">
          opener
        </button>
        {open && (
          <DisplacedScenesDialog
            novelId={NOVEL}
            chapters={props.chapters ?? [CH1, CH2]}
            activeChapterId={props.activeChapterId ?? CH1.id}
            openerId="opener"
            onClose={() => {
              onClose();
              close();
            }}
            onRestored={onRestored}
          />
        )}
      </QueryClientProvider>
    );
  }
  const utils = render(<Harness />);
  return { ...utils, onClose, onRestored };
}

beforeEach(() => {
  applyLocale("de");
  api.GET.mockReset();
  api.POST.mockReset();
  scriptApi();
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.clearAllMocks();
});

describe("the replaced-scenes dialog", () => {
  it("groups entries by import and previews paragraphs only after selection", async () => {
    renderDialog();
    const dialog = await screen.findByRole("dialog");
    expect(
      within(dialog).getByRole("heading", { name: catalogText(de, "writing.displaced.title") }),
    ).toBeTruthy();
    const groups = await within(dialog).findAllByTestId("displaced-import-group");
    expect(groups).toHaveLength(2);
    expect(groups[0]?.getAttribute("data-import-id")).toBe("imp-new");
    expect(groups[1]?.getAttribute("data-import-id")).toBe("imp-old");
    const entries = within(dialog).getAllByTestId("displaced-entry");
    expect(entries.map((entry) => entry.getAttribute("data-version-id"))).toEqual([
      "v1",
      "v2",
      "v3",
    ]);
    expect(entries[0]?.textContent).toContain("Erste Szene");
    expect(entries[0]?.textContent).toContain("Quelle");
    expect(entries[0]?.textContent).toContain(
      catalogText(de, "writing.displaced.position").replace("{position}", "1"),
    );
    expect(entries[1]?.textContent).toContain(
      catalogText(de, "writing.displaced.position").replace("{position}", "2"),
    );
    expect(entries[0]?.textContent).toContain("35");
    expect(entries[0]?.textContent).toContain(
      new Intl.DateTimeFormat("de", { dateStyle: "medium", timeStyle: "short" }).format(
        new Date(ENTRY_ONE.created_at),
      ),
    );
    expect(
      api.GET.mock.calls.filter(([path]) => path === DETAIL_PATH),
    ).toHaveLength(0);
    expect(within(dialog).getByTestId("displaced-preview-empty")).toBeTruthy();

    fireEvent.click(entries[0] as HTMLElement);
    const paragraphs = await within(dialog).findAllByTestId("displaced-preview-paragraph");
    expect(paragraphs.map((paragraph) => paragraph.textContent)).toEqual([
      "Erster Absatz.",
      "Zweiter Absatz mit Umbruch.",
    ]);
    expect(
      api.GET.mock.calls.filter(([path]) => path === DETAIL_PATH),
    ).toHaveLength(1);
  });

  it("requires an entry and a valid chapter, shows pending, then reports success", async () => {
    const onRestored = vi.fn();
    const restoredAnswer = reply.post(RESTORE_PATH, 201, RESTORED);
    const strictRestore = strictReply(restoredAnswer, { params: { path: { novel_id: NOVEL, version_id: ENTRY_ONE.id } }, body: { chapter_id: CH2.id } });
    let resolveRestore!: () => void;
    api.POST.mockImplementationOnce((path: string, init?: unknown) => {
      const answer = strictRestore(path, init);
      return new Promise((resolve) => {
        resolveRestore = () => resolve(answer);
      });
    });
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    renderDialog({ onRestored });

    const dialog = await screen.findByRole("dialog");
    const select = within(dialog).getByLabelText(
      catalogText(de, "writing.displaced.targetChapter"),
    ) as HTMLSelectElement;
    expect(select.value).toBe(CH1.id);
    const restore = within(dialog).getByTestId(
      "displaced-restore-button",
    ) as HTMLButtonElement;
    expect(restore.disabled).toBe(true);

    const entry = (await within(dialog).findAllByTestId("displaced-entry"))[0] as HTMLElement;
    fireEvent.click(entry);
    expect(restore.disabled).toBe(false);
    fireEvent.change(select, { target: { value: "" } });
    expect(restore.disabled).toBe(true);
    fireEvent.change(select, { target: { value: CH2.id } });
    expect(restore.disabled).toBe(false);

    fireEvent.click(restore);
    await waitFor(() => expect(resolveRestore).toBeDefined());
    expect(api.POST).toHaveBeenCalledWith(RESTORE_PATH, {
      params: { path: { novel_id: NOVEL, version_id: ENTRY_ONE.id } },
      body: { chapter_id: CH2.id },
    });
    await waitFor(() => expect(restore.getAttribute("aria-busy")).toBe("true"));
    expect(restore.disabled).toBe(true);
    expect(restore.textContent).toContain(catalogText(de, "writing.displaced.restoring"));

    resolveRestore();
    await waitFor(() => expect(onRestored).toHaveBeenCalledWith(RESTORED));
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const delivered = await (api.POST.mock.results[0]?.value as Promise<{ response: Response }>);
    expect(delivered).toBe(restoredAnswer);
    expect(delivered.response.status).toBe(201);
    await waitFor(() => {
      const keys = invalidate.mock.calls.map(
        ([filters]) => (filters as { queryKey?: unknown[] } | undefined)?.queryKey,
      );
      expect(keys).toContainEqual(["scenes", CH2.id]);
      expect(keys).toContainEqual(["chapters", NOVEL]);
      expect(keys).toContainEqual(["novels"]);
      expect(keys).toContainEqual(["activity"]);
    });
    invalidate.mockRestore();
  });

  it("shows list, preview and restore failures as visible alerts", async () => {
    let listFails = true;
    let detailFails = true;
    api.GET.mockImplementation(
      async (
        path: string,
        init?: { params?: { path?: Record<string, string> } },
      ) => {
        if (path === LIST_PATH) {
          return listFails
            ? reply.get(LIST_PATH, 404, { detail: "novel not found" })
            : reply.get(LIST_PATH, 200, ENTRIES);
        }
        if (path === DETAIL_PATH) {
          const versionId = init?.params?.path?.version_id;
          if (detailFails) return reply.get(DETAIL_PATH, 404, { detail: "scene not found" });
          if (versionId === ENTRY_ONE.id) return reply.get(DETAIL_PATH, 200, DETAIL_ONE);
          if (versionId === ENTRY_TWO.id) return reply.get(DETAIL_PATH, 200, DETAIL_TWO);
          return reply.get(DETAIL_PATH, 200, DETAIL_OLD);
        }
        throw new Error(`unexpected GET: ${path}`);
      },
    );
    api.POST.mockImplementation(strictReply(reply.post(RESTORE_PATH, 404, { detail: "scene not found" }), { params: { path: { novel_id: NOVEL, version_id: ENTRY_ONE.id } }, body: { chapter_id: CH2.id } }));
    renderDialog();
    const dialog = await screen.findByRole("dialog");
    const listError = await within(dialog).findByTestId("displaced-list-error");
    expect(within(listError).getByRole("alert")).toBeTruthy();
    listFails = false;
    fireEvent.click(
      within(listError).getByRole("button", {
        name: catalogText(de, "writing.displaced.retry"),
      }),
    );
    const entry = (await within(dialog).findAllByTestId("displaced-entry"))[0] as HTMLElement;
    fireEvent.click(entry);
    const previewError = await within(dialog).findByTestId("displaced-preview-error");
    expect(within(previewError).getByRole("alert")).toBeTruthy();
    detailFails = false;
    fireEvent.click(
      within(previewError).getByRole("button", {
        name: catalogText(de, "writing.displaced.retry"),
      }),
    );
    expect(await within(dialog).findAllByTestId("displaced-preview-paragraph")).toHaveLength(2);

    fireEvent.change(
      within(dialog).getByLabelText(catalogText(de, "writing.displaced.targetChapter")),
      { target: { value: CH2.id } },
    );
    fireEvent.click(within(dialog).getByTestId("displaced-restore-button"));
    const restoreError = await within(dialog).findByTestId("displaced-restore-error");
    expect(within(restoreError).getByRole("alert")).toBeTruthy();
    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(api.POST).toHaveBeenCalledWith(RESTORE_PATH, {
      params: { path: { novel_id: NOVEL, version_id: ENTRY_ONE.id } },
      body: { chapter_id: CH2.id },
    });
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(
      (api.POST.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(404);
  });

  it("lands on the first entry, traps Tab and Shift+Tab, and Escape returns focus", async () => {
    queryClient.setQueryData(["writing", "displaced-scenes", NOVEL], ENTRIES);
    const onClose = vi.fn();
    renderDialog({ onClose });
    const dialog = await screen.findByRole("dialog");
    const entries = within(dialog).getAllByTestId("displaced-entry");
    expect(document.activeElement).toBe(entries[0]);
    const cross = within(dialog).getByRole("button", {
      name: catalogText(de, "writing.workspace.crud.close"),
    });
    const cancel = within(dialog).getByRole("button", {
      name: catalogText(de, "writing.workspace.crud.cancel"),
    });
    cross.focus();
    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(cancel);
    cancel.focus();
    fireEvent.keyDown(document, { key: "Tab" });
    expect(document.activeElement).toBe(cross);

    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(onClose).toHaveBeenCalled();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "opener" }));
  });
});
