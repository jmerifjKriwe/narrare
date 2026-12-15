// @vitest-environment jsdom
/**
 * The comments face (2.4 Task 4): creating from the bar's captured
 * selection (quote + context, behind the flush gate), the two state
 * badges with resolve/reopen, the scene-level form with its derived
 * moved flag, and the ambiguous refusal's widen copy. The typed client
 * is mocked at `@shell/lib/api/client`, the autosave seam is a recording
 * stub at the boundary `WorkspacePage`'s split guard uses.
 */
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

configure({ asyncUtilTimeout: 5000 });
import { QueryClientProvider } from "@tanstack/react-query";
import { queryClient } from "@shell/lib/query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import { client } from "@shell/lib/api/client";
import { applyLocale } from "@shell/lib/locale";
import { catalogText, de } from "@shell/lib/test/catalogs";

import { anchorIndexFromStoredText } from "./anchorMap";
import { CommentPanel } from "./CommentPanel";
import { commentDecorations } from "./commentDecorations";
import {
  invalidateSceneVersionReads,
  sceneCommentsKey,
  sceneDiffKeyPrefix,
  sceneVersionsKey,
  type SceneComment,
} from "./structure";

const get = vi.mocked(client.GET);
const post = vi.mocked(client.POST);

function commentRow(overrides: Partial<SceneComment> = {}): SceneComment {
  return {
    id: "c1",
    scene_id: "s1",
    novel_id: "n1",
    scene_version_id: "v1",
    body: "this rushes",
    state: "open",
    quote: "bravo",
    prefix: "Alpha ",
    suffix: " charlie.",
    start_n: 6,
    end_n: 11,
    anchor_state: "current",
    checked_start_n: 6,
    checked_end_n: 11,
    scene_moved: false,
    created_at: "2026-12-14T10:00:00Z",
    updated_at: "2026-12-14T10:00:00Z",
    ...overrides,
  };
}

let rows: SceneComment[] = [];

function renderPanel(
  props: {
    flushOutcome?: "clean" | "saved" | "failed" | "stale";
    flushImpl?: () => Promise<"clean" | "saved" | "failed" | "stale">;
    calls?: string[];
    selection?: { quote: string; contextBefore: string; contextAfter: string } | null;
    onJumpToPassage?: (comment: SceneComment) => void;
    onSelectionConsumed?: () => void;
  } = {},
) {
  const flush = vi.fn(async () => {
    props.calls?.push("flush");
    return props.flushImpl !== undefined ? props.flushImpl() : (props.flushOutcome ?? "saved");
  });
  const utils = render(
    <QueryClientProvider client={queryClient}>
      <CommentPanel
        sceneId="s1"
        flush={flush}
        selection={props.selection ?? null}
        {...(props.onJumpToPassage !== undefined
          ? { onJumpToPassage: props.onJumpToPassage }
          : {})}
        {...(props.onSelectionConsumed !== undefined
          ? { onSelectionConsumed: props.onSelectionConsumed }
          : {})}
      />
    </QueryClientProvider>,
  );
  return { ...utils, flush };
}

beforeEach(() => {
  queryClient.clear();
  applyLocale("de");
  vi.stubGlobal("navigator", { language: "de-DE", languages: ["de-DE"], userAgent: "jsdom" });
  get.mockReset();
  post.mockReset();
  rows = [];
  get.mockImplementation((async () => {
    return { data: rows, response: { ok: true, status: 200 } };
  }) as never);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("the comments face", () => {
  it("test_create_from_selection_sends_quote_and_context", async () => {
    const calls: string[] = [];
    post.mockImplementation((async (path: string) => {
      calls.push(path);
      return { data: commentRow(), response: { ok: true, status: 201 } };
    }) as never);
    const onSelectionConsumed = vi.fn();
    renderPanel({
      calls,
      onSelectionConsumed,
      selection: { quote: "bravo", contextBefore: "Alpha ", contextAfter: " charlie" },
    });

    expect(screen.getByTestId("comment-selection-quote").textContent).toContain("bravo");
    expect(screen.getByText(catalogText(de, "writing.comments.snapshotNote"))).toBeTruthy();
    fireEvent.change(screen.getByPlaceholderText(catalogText(de, "writing.comments.bodyPlaceholder")), {
      target: { value: "this rushes" },
    });
    fireEvent.click(screen.getByTestId("comment-create"));

    await waitFor(() => expect(post).toHaveBeenCalled());
    expect(calls[0]).toBe("flush");
    expect(calls[1]).toContain("/comments");
    const init = (post.mock.calls.at(-1) as unknown[])[1] as { body: unknown };
    expect(init.body).toEqual({
      body: "this rushes",
      quote: "bravo",
      context_before: "Alpha ",
      context_after: " charlie",
    });
    await waitFor(() => expect(onSelectionConsumed).toHaveBeenCalled());
  });

  it("test_resolve_reopen_badges", async () => {
    rows = [commentRow()];
    post.mockImplementation((async (path: string) => {
      if (path.includes("/resolve")) {
        rows = [commentRow({ state: "resolved" })];
        return { data: rows[0], response: { ok: true, status: 200 } };
      }
      rows = [commentRow({ state: "open" })];
      return { data: rows[0], response: { ok: true, status: 200 } };
    }) as never);
    renderPanel();

    const row = await screen.findByTestId("comment-row");
    expect(within(row).getByTestId("comment-state-badge").textContent).toContain(
      catalogText(de, "writing.comments.state.open"),
    );
    expect(within(row).getByTestId("comment-anchor-badge").textContent).toContain(
      catalogText(de, "writing.anchor.current"),
    );

    fireEvent.click(within(row).getByTestId("comment-resolve-toggle"));
    await waitFor(() => {
      const fresh = screen.getByTestId("comment-row");
      expect(within(fresh).getByTestId("comment-state-badge").textContent).toContain(
        catalogText(de, "writing.comments.state.resolved"),
      );
    });
    // The anchor badge stands untouched by the editorial flip.
    expect(
      within(screen.getByTestId("comment-row")).getByTestId("comment-anchor-badge").textContent,
    ).toContain(catalogText(de, "writing.anchor.current"));

    fireEvent.click(
      within(screen.getByTestId("comment-row")).getByTestId("comment-resolve-toggle"),
    );
    await waitFor(() => {
      const fresh = screen.getByTestId("comment-row");
      expect(within(fresh).getByTestId("comment-state-badge").textContent).toContain(
        catalogText(de, "writing.comments.state.open"),
      );
    });
  });

  it("test_scene_level_form_and_scene_moved_flag", async () => {
    rows = [
      commentRow({
        id: "c-scene",
        body: "this scene rushes",
        quote: null,
        prefix: null,
        suffix: null,
        start_n: null,
        end_n: null,
        anchor_state: null,
        checked_start_n: null,
        checked_end_n: null,
        scene_moved: true,
      }),
    ];
    post.mockImplementation((async () => {
      return { data: commentRow({ id: "c-new" }), response: { ok: true, status: 201 } };
    }) as never);
    renderPanel();

    const row = await screen.findByTestId("comment-row");
    expect(within(row).getByTestId("comment-anchor-badge").textContent).toContain(
      catalogText(de, "writing.anchor.sceneLevel"),
    );
    expect(within(row).getByTestId("comment-scene-moved").textContent).toContain(
      catalogText(de, "writing.comments.sceneMoved"),
    );
    expect(within(row).queryByTestId("comment-jump")).toBeNull();

    fireEvent.change(screen.getByPlaceholderText(catalogText(de, "writing.comments.bodyPlaceholder")), {
      target: { value: "a scene note" },
    });
    fireEvent.click(screen.getByTestId("comment-create"));
    await waitFor(() => expect(post).toHaveBeenCalled());
    const init = (post.mock.calls.at(-1) as unknown[])[1] as { body: unknown };
    expect(init.body).toEqual({ body: "a scene note" });
  });

  it("test_ambiguous_create_shows_widen_copy", async () => {
    post.mockImplementation((async () => {
      return {
        data: undefined,
        error: { detail: { detail: "ambiguous passage: 2 candidates match", candidates: 2 } },
        response: { ok: false, status: 422 },
      };
    }) as never);
    renderPanel({
      selection: { quote: "bravo", contextBefore: "", contextAfter: "" },
    });

    fireEvent.change(screen.getByPlaceholderText(catalogText(de, "writing.comments.bodyPlaceholder")), {
      target: { value: "which one?" },
    });
    fireEvent.click(screen.getByTestId("comment-create"));

    const alert = await screen.findByTestId("comment-ambiguous");
    expect(alert.textContent).toContain("2-mal");
    expect(alert.textContent).toContain("mehr Text");
  });

  it("test_shifted_badge_and_decoration_target", async () => {
    rows = [
      commentRow({
        anchor_state: "shifted",
        checked_start_n: 12,
        checked_end_n: 17,
      }),
    ];
    renderPanel({ onJumpToPassage: vi.fn() });

    const row = await screen.findByTestId("comment-row");
    expect(within(row).getByTestId("comment-anchor-badge").textContent).toContain(
      catalogText(de, "writing.anchor.shifted"),
    );
    // A shifted anchor still jumps: its checked place exists.
    expect(within(row).getByTestId("comment-jump")).toBeTruthy();

    const index = anchorIndexFromStoredText("Zero. Alpha bravo charlie delta.");
    const start = index.normalText.indexOf("bravo");
    expect(start).toBeGreaterThanOrEqual(0);
    const decos = commentDecorations(
      [{ id: "c1", anchorState: "shifted", checkedStartN: start, checkedEndN: start + 5 }],
      index,
    );
    expect(decos).toHaveLength(1);
    const deco = decos[0];
    if (deco === undefined) throw new Error("expected exactly one decoration");
    expect(deco.from).toBe(index.editorPosOfChar[start]);
    expect(deco.to).toBe(
      (index.editorPosOfChar[start + 4] ?? 0) + (index.editorLengthOfChar[start + 4] ?? 1),
    );
  });

  it("test_stale_and_ambiguous_draw_no_decoration", async () => {
    rows = [
      commentRow({
        id: "c-stale",
        anchor_state: "stale",
        checked_start_n: null,
        checked_end_n: null,
      }),
      commentRow({
        id: "c-amb",
        anchor_state: "ambiguous",
        checked_start_n: null,
        checked_end_n: null,
      }),
    ];
    renderPanel();

    const panelRows = await screen.findAllByTestId("comment-row");
    expect(panelRows).toHaveLength(2);
    const staleRow = panelRows[0];
    const ambRow = panelRows[1];
    if (staleRow === undefined || ambRow === undefined) {
      throw new Error("expected two comment rows");
    }
    expect(within(staleRow).getByTestId("comment-anchor-badge").textContent).toContain(
      catalogText(de, "writing.anchor.stale"),
    );
    expect(within(ambRow).getByTestId("comment-anchor-badge").textContent).toContain(
      catalogText(de, "writing.anchor.ambiguous"),
    );
    // No checked place exists, so no jump door either.
    expect(within(staleRow).queryByTestId("comment-jump")).toBeNull();
    expect(within(ambRow).queryByTestId("comment-jump")).toBeNull();

    const index = anchorIndexFromStoredText("Alpha bravo charlie delta.");
    expect(
      commentDecorations(
        [
          { id: "c-stale", anchorState: "stale", checkedStartN: null, checkedEndN: null },
          { id: "c-amb", anchorState: "ambiguous", checkedStartN: null, checkedEndN: null },
          { id: "c-lvl", anchorState: null, checkedStartN: null, checkedEndN: null },
        ],
        index,
      ),
    ).toEqual([]);
  });
});

describe("PR #1435 round-2 pins", () => {
  it("test_create_double_submit_creates_once", async () => {
    let created = 0;
    post.mockImplementation((async (path: string) => {
      if (path.includes("/comments")) {
        created += 1;
        return { data: commentRow({ id: "c-new" }), response: { ok: true, status: 201 } };
      }
      return { data: commentRow(), response: { ok: true, status: 200 } };
    }) as never);
    let resolveFlush!: (outcome: "saved") => void;
    renderPanel({
      flushImpl: () =>
        new Promise<"saved">((resolve) => {
          resolveFlush = resolve;
        }),
      selection: { quote: "bravo", contextBefore: "Alpha ", contextAfter: " charlie" },
    });
    fireEvent.change(screen.getByPlaceholderText(catalogText(de, "writing.comments.bodyPlaceholder")), {
      target: { value: "this rushes" },
    });
    fireEvent.click(screen.getByTestId("comment-create"));
    fireEvent.click(screen.getByTestId("comment-create"));
    resolveFlush("saved");
    await waitFor(() => expect(created).toBe(1));
  });

  it("test_resolve_failure_surfaces_notice", async () => {
    rows = [commentRow()];
    post.mockImplementation((async () => {
      throw new Error("network down");
    }) as never);
    renderPanel();
    const row = await screen.findByTestId("comment-row");
    fireEvent.click(within(row).getByTestId("comment-resolve-toggle"));
    await waitFor(() =>
      expect(
        screen.getByText(catalogText(de, "writing.comments.actionFailed")),
      ).toBeTruthy(),
    );
  });

  it("test_invalidate_version_reads_covers_all_families", () => {
    const keys = [sceneCommentsKey("s1"), sceneVersionsKey("s1"), sceneDiffKeyPrefix("s1")];
    for (const key of keys) queryClient.setQueryData(key, []);
    invalidateSceneVersionReads("s1");
    for (const key of keys) {
      expect(queryClient.getQueryState(key)?.isInvalidated).toBe(true);
    }
  });
});
