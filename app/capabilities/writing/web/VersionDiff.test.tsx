// @vitest-environment jsdom
/**
 * The derived diff face (2.4 Task 3 + fix round): equal hunks render
 * plain on both sides, marks follow the server-decided pair kind over
 * normal-form tokens (a marker-only change on an unchanged word stays
 * unmarked), a null word-pairs replace carries the honest word-by-word
 * note, the too-large answer renders its refusal instead of hunks,
 * restore hands back to the history face's confirmation instead of
 * posting from the pane, and snapshot/restore invalidate the diff
 * cache family. The typed client is mocked at `@shell/lib/api/client`,
 * as in the history face's suite.
 */
import {
  cleanup,
  configure,
  fireEvent,
  render,
  renderHook,
  screen,
  waitFor,
  act,
} from "@testing-library/react";

configure({ asyncUtilTimeout: 5000 });
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import { client, type Scene } from "@shell/lib/api/client";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { catalogText, de } from "@shell/lib/test/catalogs";

import {
  type SceneDiff,
  useRestoreSceneVersion,
  useSnapshotSceneVersion,
} from "./structure";
import { VersionDiff } from "./VersionDiff";

const get = vi.mocked(client.GET);
const post = vi.mocked(client.POST);

function sceneRow(overrides: Partial<Scene> = {}): Scene {
  return {
    id: "s1",
    chapter_id: "c1",
    title: "Scene",
    body: "The *swift* brown fox jumps.",
    setting: null,
    story_time: null,
    position: 1,
    word_count: 5,
    body_version: "v-live",
    created_at: "2026-12-14T09:00:00Z",
    updated_at: "2026-12-14T09:30:00Z",
    ...overrides,
  };
}

function equalHunk(): SceneDiff["hunks"][number] {
  return {
    kind: "equal",
    old_start: 0,
    old_end: 1,
    new_start: 0,
    new_end: 1,
    old_texts: ["Alpha one."],
    new_texts: ["Alpha one."],
    word_pairs: null,
  };
}

function renderDiff(props: { onRestoreRequest?: () => void } = {}) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <VersionDiff
        sceneId="s1"
        versionId="v-old"
        against="live"
        {...(props.onRestoreRequest !== undefined
          ? { onRestoreRequest: props.onRestoreRequest }
          : {})}
      />
    </QueryClientProvider>,
  );
}

function answerDiff(diff: SceneDiff) {
  get.mockResolvedValue({
    data: diff,
    response: { ok: true, status: 200 },
  } as never);
}

beforeEach(() => {
  applyLocale("de");
  vi.stubGlobal("navigator", { language: "de-DE", languages: ["de-DE"], userAgent: "jsdom" });
  get.mockReset();
  post.mockReset();
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("the version diff face", () => {
  it("test_renders_equal_hunks_without_marks", async () => {
    answerDiff({
      too_large: false,
      paragraphs_added: 0,
      paragraphs_removed: 0,
      hunks: [equalHunk()],
    });
    renderDiff();

    await screen.findAllByTestId("version-diff-hunk");
    expect(screen.getAllByText("Alpha one.")).toHaveLength(2);
    expect(screen.queryAllByTestId("version-diff-changed")).toHaveLength(0);
    expect(screen.getByTestId("version-diff").textContent).toContain(
      catalogText(de, "writing.diff.savedText"),
    );
  });

  it("test_marks_only_changed_words", async () => {
    answerDiff({
      too_large: false,
      paragraphs_added: 1,
      paragraphs_removed: 1,
      hunks: [
        {
          kind: "replace",
          old_start: 0,
          old_end: 1,
          new_start: 0,
          new_end: 1,
          old_texts: ["The quick brown fox jumps."],
          new_texts: ["The *swift* brown fox jumps."],
          word_pairs: [
            [
              { old: "The", new: "The", kind: "equal", old_sep_before: "", new_sep_before: "" },
              {
                old: "quick",
                new: "*swift*",
                kind: "replace",
                old_sep_before: " ",
                new_sep_before: " ",
              },
              { old: "brown", new: "brown", kind: "equal", old_sep_before: " ", new_sep_before: " " },
              { old: "fox", new: "fox", kind: "equal", old_sep_before: " ", new_sep_before: " " },
              {
                old: "jumps.",
                new: "jumps.",
                kind: "equal",
                old_sep_before: " ",
                new_sep_before: " ",
              },
            ],
          ],
        },
      ],
    });
    renderDiff();

    const changed = await screen.findAllByTestId("version-diff-changed");
    expect(changed.map((node) => node.textContent)).toEqual(["quick", "*swift*"]);
    const pane = screen.getByTestId("version-diff");
    expect(pane.textContent).toContain("brown");
    // The de catalog wording with the count interpolated by the i18n seam.
    expect(pane.textContent).toContain("1 hinzugefügt");
    expect(screen.queryByTestId("version-diff-words-uncompared")).toBeNull();
  });

  it("test_marker_growth_marks_only_inserted_word", async () => {
    // goodbye is equal on the normal-form diff (kind equal) although
    // the stored tokens differ (goodbye* vs goodbye): it stays
    // unmarked on both sides; only the inserted softly* is marked.
    answerDiff({
      too_large: false,
      paragraphs_added: 1,
      paragraphs_removed: 1,
      hunks: [
        {
          kind: "replace",
          old_start: 0,
          old_end: 1,
          new_start: 0,
          new_end: 1,
          old_texts: ["*She said goodbye*"],
          new_texts: ["*She said goodbye softly*"],
          word_pairs: [
            [
              { old: "*She", new: "*She", kind: "equal", old_sep_before: "", new_sep_before: "" },
              { old: "said", new: "said", kind: "equal", old_sep_before: " ", new_sep_before: " " },
              {
                old: "goodbye*",
                new: "goodbye",
                kind: "equal",
                old_sep_before: " ",
                new_sep_before: " ",
              },
              {
                old: "",
                new: "softly*",
                kind: "insert",
                old_sep_before: "",
                new_sep_before: " ",
              },
            ],
          ],
        },
      ],
    });
    renderDiff();

    const changed = await screen.findAllByTestId("version-diff-changed");
    expect(changed.map((node) => node.textContent)).toEqual(["softly*"]);
    expect(screen.getByTestId("version-diff").textContent).toContain("goodbye*");
    expect(screen.getByTestId("version-diff").textContent).toContain("goodbye softly*");
  });

  it("test_renders_word_by_word_unavailable_note_for_null_pairs", async () => {
    answerDiff({
      too_large: false,
      paragraphs_added: 1,
      paragraphs_removed: 1,
      hunks: [
        {
          kind: "replace",
          old_start: 0,
          old_end: 1,
          new_start: 0,
          new_end: 1,
          old_texts: ["Cats sleep quietly all day long."],
          new_texts: ["Quantum zebras orbit Jupiter silently tonight."],
          word_pairs: null,
        },
      ],
    });
    renderDiff();

    const note = await screen.findByTestId("version-diff-words-uncompared");
    expect(note.textContent).toContain(catalogText(de, "writing.diff.wordByWordUnavailable"));
    expect(screen.queryAllByTestId("version-diff-changed")).toHaveLength(0);
    const pane = screen.getByTestId("version-diff");
    expect(pane.textContent).toContain("Cats sleep quietly all day long.");
    expect(pane.textContent).toContain("Quantum zebras orbit Jupiter silently tonight.");
  });

  it("test_renders_too_large_state", async () => {
    answerDiff({
      too_large: true,
      paragraphs_added: null,
      paragraphs_removed: null,
      hunks: [],
    });
    renderDiff();

    const refusal = await screen.findByTestId("version-diff-too-large");
    expect(refusal.textContent).toContain(catalogText(de, "writing.diff.tooLarge"));
    expect(refusal.textContent).toContain(catalogText(de, "writing.diff.tooLargeBody"));
    expect(screen.queryAllByTestId("version-diff-hunk")).toHaveLength(0);
  });

  it("test_restore_hands_back_to_history_confirm", async () => {
    answerDiff({
      too_large: false,
      paragraphs_added: 0,
      paragraphs_removed: 0,
      hunks: [equalHunk()],
    });
    const onRestoreRequest = vi.fn();
    renderDiff({ onRestoreRequest });

    fireEvent.click(await screen.findByTestId("version-diff-restore"));

    // The pane itself posts nothing: the section 6.2 confirmation
    // (flush gate, dirty snapshot-first door) belongs to the history
    // face, and this button only hands the request back to it.
    expect(onRestoreRequest).toHaveBeenCalledTimes(1);
    expect(post).not.toHaveBeenCalled();
  });
});

describe("the diff cache family", () => {
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );

  it("test_snapshot_invalidates_diff_family", async () => {
    post.mockResolvedValue({
      data: { id: "v-new" },
      response: { ok: true, status: 201 },
    } as never);
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    const { result } = renderHook(() => useSnapshotSceneVersion("s1"), { wrapper });

    await act(async () => {
      await result.current.mutateAsync({});
    });

    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["writing", "scene-diff", "s1"] });
  });

  it("test_restore_invalidates_diff_family", async () => {
    post.mockResolvedValue({
      data: sceneRow(),
      response: { ok: true, status: 200 },
    } as never);
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    const { result } = renderHook(() => useRestoreSceneVersion("s1"), { wrapper });

    await act(async () => {
      await result.current.mutateAsync({ versionId: "v-old", expectedVersion: "v-live" });
    });

    await waitFor(() =>
      expect(invalidate).toHaveBeenCalledWith({ queryKey: ["writing", "scene-diff", "s1"] }),
    );
  });
});