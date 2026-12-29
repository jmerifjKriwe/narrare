// @vitest-environment jsdom
/**
 * The version history face (2.4 Task 2): the list in server order with
 * the hash-derived live flag, the snapshot's flush-before-posting guard,
 * the dirty restore's snapshot-first door, and the 409's stored scene
 * surfaced instead of a silent retry. The autosave seam is a recording
 * stub at the same boundary `WorkspacePage`'s split guard uses; the
 * typed client is mocked at `@shell/lib/api/client`.
 */
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

configure({ asyncUtilTimeout: 5000 });
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useState } from "react";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

const operationsOverride = vi.hoisted(() => ({
  titleKey: null as string | null,
  purposeKey: null as string | null,
}));

vi.mock("@shell/lib/operations", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@shell/lib/operations")>();
  return {
    ...actual,
    operationById: (id: Parameters<typeof actual.operationById>[0]) => {
      const row = actual.operationById(id);
      return {
        ...row,
        titleKey: operationsOverride.titleKey ?? row.titleKey,
        purposeKey: operationsOverride.purposeKey ?? row.purposeKey,
      };
    },
  };
});

import { client, type Scene } from "@shell/lib/api/client";
import { setCatalog } from "@shell/lib/catalog";
import { applyLocale } from "@shell/lib/locale";
import { catalogText, de } from "@shell/lib/test/catalogs";

import type { SceneVersion } from "./structure";
import { VersionHistory, type RestoreFailure } from "./VersionHistory";

const get = vi.mocked(client.GET);
const post = vi.mocked(client.POST);

function versionRow(overrides: Partial<SceneVersion> = {}): SceneVersion {
  return {
    id: "v-old",
    scene_id: "s1",
    novel_id: "n1",
    kind: "manual",
    label: null,
    restored_from_version_id: null,
    char_count: 17,
    content_hash: "hash-old",
    created_at: "2026-12-14T10:00:00Z",
    is_live: false,
    ...overrides,
  };
}

function sceneRow(overrides: Partial<Scene> = {}): Scene {
  return {
    id: "s1",
    chapter_id: "c1",
    title: "Scene",
    body: "Alpha scene text.",
    setting: null,
    story_time: null,
    position: 1,
    word_count: 3,
    body_version: "v-live",
    created_at: "2026-12-14T09:00:00Z",
    updated_at: "2026-12-14T09:30:00Z",
    ...overrides,
  };
}

function renderHistory(
  props: {
    dirty?: boolean;
    calls?: string[];
    flushOutcome?: "clean" | "saved" | "failed" | "stale";
    flushImpl?: () => Promise<"clean" | "saved" | "failed" | "stale">;
    onRestored?: (scene: Scene) => void | Promise<void>;
    runRestore?: (restore: () => Promise<void>) => Promise<void>;
  } = {},
) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const flush = vi.fn(async () => {
    props.calls?.push("flush");
    return props.flushImpl !== undefined ? props.flushImpl() : (props.flushOutcome ?? "saved");
  });
  const documentVersion = vi.fn(() => "v-after-flush");
  // The page's persisted entry, held here as state (#1478): the harness
  // keeps the failure across the face's re-renders, merges every patch
  // per slot, and records the patches, so the assertions read what the
  // real page projects. It does not replay the page's stamp check: the
  // superseded-flight rule is exercised by the WorkspacePage tests.
  const failures: Array<Partial<RestoreFailure>> = [];
  let writeStamps = 0;
  function Harness() {
    const [failure, setFailure] = useState<RestoreFailure>({ notice: null, conflict: null });
    return (
      <QueryClientProvider client={queryClient}>
        <VersionHistory
          sceneId="s1"
          chapterId="c1"
          novelId="n1"
          dirty={props.dirty ?? false}
          flush={flush}
          documentVersion={documentVersion}
          {...(props.onRestored !== undefined ? { onRestored: props.onRestored } : {})}
          restoreBusy={false}
          runRestore={props.runRestore ?? ((restore) => restore())}
          failure={failure}
          beginWrite={() => ++writeStamps}
          onFailure={(patch) => {
            failures.push(patch);
            setFailure((current) => ({ ...current, ...patch }));
          }}
        />
      </QueryClientProvider>
    );
  }
  const utils = render(<Harness />);
  return { ...utils, flush, documentVersion, failures };
}

function answerVersions(rows: SceneVersion[]) {
  get.mockResolvedValue({
    data: rows,
    response: { ok: true, status: 200 },
  } as never);
}

beforeEach(() => {
  operationsOverride.titleKey = null;
  operationsOverride.purposeKey = null;
  applyLocale("de");
  vi.stubGlobal("navigator", { language: "de-DE", languages: ["de-DE"], userAgent: "jsdom" });
  get.mockReset();
  post.mockReset();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("the version history face", () => {
  it("labels the restore door, its accessible name and the confirm button from the operation description", async () => {
    answerVersions([versionRow()]);
    renderHistory();

    const door = await screen.findByTestId("version-restore-door");
    const title = catalogText(de, "writing.restore-scene-version.title");
    expect(door.textContent).toContain(title);
    expect(door.getAttribute("aria-label")).toBe(title);
    fireEvent.click(door);
    const confirmButton = await screen.findByTestId("version-restore-confirm-button");
    expect(confirmButton.textContent).toContain(title);
  });

  it("explains the clean-case confirmation from the operation description", async () => {
    answerVersions([versionRow()]);
    renderHistory();

    fireEvent.click(await screen.findByTestId("version-restore-door"));
    const confirm = await screen.findByTestId("version-restore-confirm");
    expect(confirm.textContent).toContain(catalogText(de, "writing.restore-scene-version.purpose"));
  });

  it("a changed catalog text reaches the door", async () => {
    answerVersions([versionRow()]);
    const original = de;
    if (original === undefined) throw new Error("missing catalog: de");
    setCatalog("de", { ...original, "writing.restore-scene-version.title": "Zurückholen" });
    try {
      renderHistory();
      const door = await screen.findByTestId("version-restore-door");
      expect(door.textContent).toContain("Zurückholen");
      expect(door.getAttribute("aria-label")).toBe("Zurückholen");
      fireEvent.click(door);
      const confirmButton = await screen.findByTestId("version-restore-confirm-button");
      expect(confirmButton.textContent).toContain("Zurückholen");
    } finally {
      setCatalog("de", original);
    }
  });

  it("a changed text reference reaches the door", async () => {
    answerVersions([versionRow()]);
    const changed = catalogText(de, "writing.versions.title");
    const changedPurpose = catalogText(de, "writing.versions.empty");
    expect(changed).not.toBe(catalogText(de, "writing.restore-scene-version.title"));
    expect(changedPurpose).not.toBe(catalogText(de, "writing.restore-scene-version.purpose"));
    operationsOverride.titleKey = "writing.versions.title";
    operationsOverride.purposeKey = "writing.versions.empty";
    try {
      renderHistory();
      const door = await screen.findByTestId("version-restore-door");
      expect(door.textContent).toContain(changed);
      expect(door.getAttribute("aria-label")).toBe(changed);
      fireEvent.click(door);
      const confirm = await screen.findByTestId("version-restore-confirm");
      expect(confirm.textContent).toContain(changedPurpose);
      expect(screen.getByTestId("version-restore-confirm-button").textContent).toContain(changed);
    } finally {
      operationsOverride.titleKey = null;
      operationsOverride.purposeKey = null;
    }
  });

  it("the dirty-case confirmation and the conflict notice are unchanged", async () => {
    answerVersions([versionRow()]);
    const stored = sceneRow({ body: "Stored other text.", body_version: "v-stored" });
    post.mockImplementation((async () => ({
      data: undefined,
      error: { detail: { code: "scene_conflict", scene: stored } },
      response: { ok: false, status: 409 },
    })) as never);
    renderHistory({ dirty: true });

    fireEvent.click(await screen.findByTestId("version-restore-door"));
    const confirm = await screen.findByTestId("version-restore-confirm");
    expect(confirm.textContent).toContain(catalogText(de, "writing.versions.restoreDirtyBody"));
    expect(confirm.textContent).not.toContain(
      catalogText(de, "writing.restore-scene-version.purpose"),
    );
    expect(screen.getByTestId("version-restore-snapshot-first").textContent).toContain(
      catalogText(de, "writing.versions.snapshotThenRestore"),
    );
    expect(screen.getByTestId("version-restore-now").textContent).toContain(
      catalogText(de, "writing.versions.restoreNow"),
    );

    fireEvent.click(screen.getByTestId("version-restore-now"));
    const conflict = await screen.findByTestId("version-restore-conflict");
    expect(conflict.textContent).toContain(catalogText(de, "writing.versions.conflictTitle"));
    expect(conflict.textContent).toContain(catalogText(de, "writing.versions.conflictBody"));
    expect(conflict.textContent).toContain("Stored other text.");
  });

  it("test_lists_versions_newest_first_with_live_flag", async () => {
    const newest = versionRow({
      id: "v-new",
      kind: "restore",
      label: "bravo",
      char_count: 30,
      is_live: false,
    });
    const older = versionRow({ id: "v-old", kind: "manual", is_live: true });
    answerVersions([newest, older]);
    renderHistory();

    const rows = await screen.findAllByTestId("version-row");
    expect(rows.map((row) => row.dataset.versionId)).toEqual(["v-new", "v-old"]);
    const [firstRow, secondRow] = rows;
    if (firstRow === undefined || secondRow === undefined) throw new Error("two rows expected");
    expect(firstRow.textContent).toContain(catalogText(de, "writing.versions.kind.restore"));
    expect(firstRow.textContent).toContain("bravo");
    expect(within(firstRow).queryByTestId("version-live-flag")).toBeNull();
    expect(within(secondRow).getByTestId("version-live-flag").textContent).toContain(
      catalogText(de, "writing.versions.live"),
    );
    expect(secondRow.textContent).toContain("17");
  });

  it("test_snapshot_flushes_before_posting", async () => {
    answerVersions([]);
    const calls: string[] = [];
    post.mockImplementation((async (path: string) => {
      calls.push(path);
      return { data: versionRow({ id: "v-new" }), response: { ok: true, status: 201 } };
    }) as never);
    renderHistory({ calls });

    fireEvent.change(
      screen.getByPlaceholderText(catalogText(de, "writing.versions.labelPlaceholder")),
      { target: { value: "Moment" } },
    );
    fireEvent.click(screen.getByTestId("version-snapshot"));

    await waitFor(() => expect(post).toHaveBeenCalled());
    expect(calls[0]).toBe("flush");
    expect(calls[1]).toContain("/versions");
    const init = (post.mock.calls.at(-1) as unknown[])[1] as { body: unknown };
    expect(init.body).toEqual({ label: "Moment" });
  });

  it("test_restore_dirty_offers_snapshot_first", async () => {
    answerVersions([versionRow()]);
    const calls: string[] = [];
    const restored = sceneRow({ body: "Alpha scene text.", body_version: "v-restored" });
    const bodies: unknown[] = [];
    post.mockImplementation((async (path: string, init: { body: unknown }) => {
      calls.push(path);
      bodies.push(init.body);
      if (path.includes("/restore")) {
        return { data: restored, response: { ok: true, status: 200 } };
      }
      return { data: versionRow({ id: "v-snap" }), response: { ok: true, status: 201 } };
    }) as never);
    const onRestored = vi.fn();
    renderHistory({ dirty: true, calls, onRestored });

    fireEvent.click(await screen.findByTestId("version-restore-door"));
    const confirm = await screen.findByTestId("version-restore-confirm");
    expect(confirm.textContent).toContain(catalogText(de, "writing.versions.restoreDirtyBody"));
    const door = screen.getByTestId("version-restore-snapshot-first");
    expect(door.textContent).toContain(catalogText(de, "writing.versions.snapshotThenRestore"));

    fireEvent.click(door);
    await waitFor(() => expect(onRestored).toHaveBeenCalledWith(restored));
    expect(calls[0]).toBe("flush");
    expect(calls[1]).toContain("/versions");
    expect(calls[2]).toContain("/restore");
    // The restore carries the stamp the flush landed (documentVersion
    // after the gate), never a pre-flush stamp.
    expect(bodies[1]).toEqual({ expected_version: "v-after-flush" });
  });

  it("test_restore_409_surfaces_stored_scene", async () => {
    answerVersions([versionRow()]);
    const stored = sceneRow({ body: "Stored other text.", body_version: "v-stored" });
    post.mockImplementation((async () => ({
      data: undefined,
      error: { detail: { code: "scene_conflict", scene: stored } },
      response: { ok: false, status: 409 },
    })) as never);
    renderHistory();

    fireEvent.click(await screen.findByTestId("version-restore-door"));
    fireEvent.click(await screen.findByTestId("version-restore-confirm-button"));

    const conflict = await screen.findByTestId("version-restore-conflict");
    expect(conflict.textContent).toContain(catalogText(de, "writing.versions.conflictTitle"));
    expect(conflict.textContent).toContain("Stored other text.");
  });

  it("test_restore_404_shows_plain_failure_and_reports_it", async () => {
    answerVersions([versionRow()]);
    post.mockImplementation((async () => ({
      data: undefined,
      error: { detail: "Scene or version not found" },
      response: { ok: false, status: 404 },
    })) as never);
    const { failures } = renderHistory();

    fireEvent.click(await screen.findByTestId("version-restore-door"));
    fireEvent.click(await screen.findByTestId("version-restore-confirm-button"));

    const notice = await screen.findByRole("alert");
    expect(notice.textContent).toContain(catalogText(de, "writing.versions.restoreFailed"));
    expect(failures.at(-1)).toEqual({ notice: "restore_failed" });
  });

  it("test_snapshot_keeps_a_standing_conflict_block", async () => {
    // The notice and the conflict are independent slots (#1478): a
    // manual snapshot clears or sets the notice beside a standing
    // conflict -- exactly the old setters.
    answerVersions([versionRow()]);
    const stored = sceneRow({ body: "Stored other text.", body_version: "v-stored" });
    let failSnapshot = false;
    post.mockImplementation((async (path: string) => {
      if (path.includes("/restore")) {
        return { data: undefined, error: { detail: { code: "scene_conflict", scene: stored } },
          response: { ok: false, status: 409 } };
      }
      if (failSnapshot) {
        return { data: undefined, error: { detail: "snapshot refused" }, response: { ok: false, status: 500 } };
      }
      return { data: versionRow({ id: "v-new" }), response: { ok: true, status: 201 } };
    }) as never);
    renderHistory();

    // Land the 409: the conflict block stands.
    fireEvent.click(await screen.findByTestId("version-restore-door"));
    fireEvent.click(await screen.findByTestId("version-restore-confirm-button"));
    expect((await screen.findByTestId("version-restore-conflict")).textContent).toContain("Stored other text.");

    // A landed snapshot clears the notice beside it -- the conflict
    // block is untouched; a refused one raises its notice beside it.
    fireEvent.click(screen.getByTestId("version-snapshot"));
    await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
    expect(screen.getByTestId("version-restore-conflict").textContent).toContain("Stored other text.");

    failSnapshot = true;
    fireEvent.click(screen.getByTestId("version-snapshot"));
    expect(await screen.findByText(catalogText(de, "writing.versions.snapshotFailed"))).toBeTruthy();
    expect(screen.getByTestId("version-restore-conflict").textContent).toContain("Stored other text.");
  });

  it("test_snapshot_flush_failure_posts_nothing", async () => {
    answerVersions([]);
    const calls: string[] = [];
    renderHistory({ calls, flushOutcome: "failed" });

    fireEvent.click(screen.getByTestId("version-snapshot"));

    const notice = await screen.findByRole("alert");
    expect(notice.textContent).toContain(catalogText(de, "writing.versions.flushFailed"));
    expect(calls).toEqual(["flush"]);
    expect(post).not.toHaveBeenCalled();
  });
  it("test_diff_restore_hands_back_to_history_confirm", async () => {
    // The diff pane's restore asks this face's confirmation: with the
    // editor dirty, the snapshot-first default door stands (6.2) --
    // the pane itself never posts a restore.
    const row = versionRow();
    post.mockImplementation((async (path: string, init: { body: unknown }) => {
      void init;
      if (path.includes("/restore")) {
        return { data: sceneRow({ body: "Alpha scene text." }), response: { ok: true, status: 200 } };
      }
      return { data: versionRow({ id: "v-snap" }), response: { ok: true, status: 201 } };
    }) as never);
    get.mockImplementation((async (path: string) => {
      if (path.includes("/diff")) {
        return {
          data: {
            too_large: false,
            paragraphs_added: 0,
            paragraphs_removed: 0,
            hunks: [
              {
                kind: "equal",
                old_start: 0,
                old_end: 1,
                new_start: 0,
                new_end: 1,
                old_texts: ["Alpha scene text."],
                new_texts: ["Alpha scene text."],
                word_pairs: null,
              },
            ],
          },
          response: { ok: true, status: 200 },
        };
      }
      return { data: [row], response: { ok: true, status: 200 } };
    }) as never);
    const onRestored = vi.fn();
    renderHistory({ dirty: true, onRestored });

    fireEvent.click(await screen.findByTestId("version-diff-door"));
    fireEvent.click(await screen.findByTestId("version-diff-restore"));

    const confirm = await screen.findByTestId("version-restore-confirm");
    expect(confirm.textContent).toContain(catalogText(de, "writing.versions.restoreDirtyBody"));
    expect(post).not.toHaveBeenCalled();

    fireEvent.click(screen.getByTestId("version-restore-snapshot-first"));
    await waitFor(() => expect(onRestored).toHaveBeenCalled());
    const paths = post.mock.calls.map((call) => String(call[0]));
    expect(paths.some((path) => path.includes("/versions"))).toBe(true);
    expect(paths.some((path) => path.includes("/restore"))).toBe(true);
  });
});

describe("the workspace restore interval", () => {
  it("runs the flush and waits for async landing inside the interval", async () => {
    answerVersions([versionRow()]);
    const restored = sceneRow({ body: "Alpha scene text.", body_version: "v-restored" });
    post.mockImplementation((async (path: string) => {
      if (path.includes("/restore")) {
        return { data: restored, response: { ok: true, status: 200 } };
      }
      return { data: versionRow({ id: "v-snap" }), response: { ok: true, status: 201 } };
    }) as never);
    const landing = Promise.withResolvers<void>();
    const calls: string[] = [];
    renderHistory({
      calls,
      runRestore: async (restore) => {
        calls.push("acquire");
        await restore();
        calls.push("release");
      },
      onRestored: async () => {
        calls.push("land");
        await landing.promise;
      },
    });

    fireEvent.click(await screen.findByTestId("version-restore-door"));
    fireEvent.click(await screen.findByTestId("version-restore-confirm-button"));
    await waitFor(() => expect(calls).toEqual(["acquire", "flush", "land"]));
    landing.resolve();
    await waitFor(() => expect(calls).toEqual(["acquire", "flush", "land", "release"]));
  });
});
