// @vitest-environment jsdom
/**
 * The scene-split seam's pure half (the scene-prose/2 change): the draft
 * each door asks for, the accelerator's post-cancel state, the title bound,
 * the platform shortcut hint and the cache surgery's idempotence.
 *
 * The editor behaviors themselves (panel, shortcut, paste guard, focus)
 * live in SceneEditor.test; this file keeps the pure decisions and the
 * page-level cache helpers close to their contracts.
 */
import { act, cleanup, configure, render, waitFor } from "@testing-library/react";
import type { Editor } from "@tiptap/core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Scene } from "@shell/lib/api/client";
import { applyLocale } from "@shell/lib/locale";
import { catalogText, de } from "@shell/lib/test/catalogs";

import { SceneEditor } from "./SceneEditor";
import {
  isSplitAcceleratorInput,
  type SceneSplitDraft,
  splitAfter,
  splitDraftFromEditor,
  splitShortcutLabel,
} from "./SceneSplit";
import { splitScenesInCache, undoSplitScenesInCache } from "./workspace";

configure({ asyncUtilTimeout: 5000 });

// jsdom lays out nothing: ProseMirror reads Range rects when it focuses.
const zeroRect = { top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0, x: 0, y: 0 } as DOMRect;
Range.prototype.getClientRects = function (): DOMRectList {
  return [zeroRect] as unknown as DOMRectList;
};
Range.prototype.getBoundingClientRect = () => zeroRect;

beforeEach(() => {
  applyLocale("de");
  vi.stubGlobal("navigator", { language: "de-DE", languages: ["de-DE"], userAgent: "jsdom" });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

/** The editor instance, mounted the way the page mounts it. */
async function mount(body: string): Promise<Editor> {
  let instance: Editor | null = null;
  render(
    <SceneEditor
      body={body}
      onChange={() => {}}
      label="Prosa"
      onReady={(editor) => {
        instance = editor;
      }}
    />,
  );
  await waitFor(() => expect(instance).not.toBeNull());
  return instance as unknown as Editor;
}

function textPosition(editor: Editor, text: string): number {
  let found = -1;
  editor.state.doc.descendants((node, at) => {
    if (found !== -1) return false;
    if (node.isText && node.text != null) {
      const index = node.text.indexOf(text);
      if (index !== -1) found = at + index + 1;
    }
    return true;
  });
  if (found === -1) throw new Error(`text not found: ${text}`);
  return found;
}

function sceneRow(id: string, position: number, overrides: Partial<Scene> = {}): Scene {
  return {
    id,
    chapter_id: "c1",
    title: id,
    body: `${id} body`,
    setting: null,
    story_time: null,
    position,
    word_count: 2,
    body_version: `v-${id}`,
    created_at: "2026-11-01T10:00:00Z",
    updated_at: "2026-11-01T10:00:00Z",
    ...overrides,
  };
}

describe("the draft each door asks for", () => {
  it("the scene menu is the safe end split, regardless of the caret", async () => {
    const editor = await mount("Vorher.\n\nNachher.");
    // Put the caret in the first paragraph: the menu still ignores it.
    editor.commands.setTextSelection(textPosition(editor, "Vorher."));
    expect(splitDraftFromEditor(editor, "menu")).toEqual({
      source: "menu",
      defaultTitle: "",
      restoreBody: "",
      before: "Vorher.\n\nNachher.",
      after: "",
      marker: false,
    });
  });

  it("the shortcut keeps the caret's paragraph as the title", async () => {
    const editor = await mount("Vorher.\n\nTitel der Szene.\n\nNachher.");
    editor.commands.setTextSelection(textPosition(editor, "Titel der Szene."));
    expect(splitDraftFromEditor(editor, "shortcut")).toEqual({
      source: "shortcut",
      defaultTitle: "Titel der Szene.",
      restoreBody: "Titel der Szene.",
      before: "Vorher.",
      after: "Nachher.",
      marker: false,
    });
  });

  it("a paragraph longer than the title bound moves whole into the new scene", async () => {
    const long = "x".repeat(250);
    const editor = await mount(long);
    editor.commands.setTextSelection(textPosition(editor, "xxx"));
    const draft = splitDraftFromEditor(editor, "shortcut");
    expect(draft).toEqual({
      source: "shortcut",
      defaultTitle: "",
      restoreBody: "",
      before: "",
      after: long,
      marker: false,
    });
    // Nothing is truncated into a title the schema would refuse.
    expect([...(draft?.defaultTitle ?? "")].length).toBeLessThanOrEqual(200);
  });

  it("an empty title restores a paragraph draft, never a marker or a block", () => {
    expect(
      splitAfter(
        {
          source: "shortcut",
          defaultTitle: "Titel.",
          restoreBody: "Titel.",
          before: "Vorher.",
          after: "Nachher.",
          marker: false,
        },
        "",
      ),
    ).toBe("Titel.\n\nNachher.");
    expect(
      splitAfter(
        {
          source: "accelerator",
          defaultTitle: "",
          restoreBody: "",
          before: "",
          after: "Nachher.",
          marker: true,
        },
        "",
      ),
    ).toBe("Nachher.");
    expect(
      splitAfter(
        {
          source: "shortcut",
          defaultTitle: "",
          restoreBody: "",
          before: "",
          after: "- eins",
          marker: false,
        },
        "",
      ),
    ).toBe("- eins");
  });

  it("a cleared title restores the serialized block, not its plain text", async () => {
    // A bold/italic paragraph would flatten if the draft rebuilt it from
    // textContent; the serialized block keeps its marks.
    const styled = await mount("**Fett** und *kursiv*.");
    const styledDraft = splitDraftFromEditor(styled, "shortcut");
    expect(styledDraft?.restoreBody).toBe("**Fett** und *kursiv*.");
    expect(splitAfter(styledDraft!, "")).toBe("**Fett** und *kursiv*.");

    // A paragraph that starts with `- ` is escaped in canonical text; the
    // restored block must keep the escape or the reload would read a list.
    const leading = await mount("\\- eins");
    const leadingDraft = splitDraftFromEditor(leading, "shortcut");
    expect(leadingDraft?.restoreBody).toBe("\\- eins");
    expect(splitAfter(leadingDraft!, "")).toBe("\\- eins");
  });
});

describe("a paragraph whose title the writer replaces", () => {
  function paragraphDraft(overrides: Partial<SceneSplitDraft> = {}): SceneSplitDraft {
    return {
      source: "shortcut",
      defaultTitle: "Titel der Szene.",
      restoreBody: "Titel der Szene.",
      before: "Vorher.",
      after: "Nachher.",
      marker: false,
      ...overrides,
    };
  }

  it("keeps the paragraph at the start of the new scene's body", () => {
    // The typed title names the scene; the paragraph was never consumed, so
    // it stays as the new scene's first prose.
    expect(splitAfter(paragraphDraft(), "Nacht")).toBe("Titel der Szene.\n\nNachher.");
    expect(splitAfter(paragraphDraft({ after: "" }), "Nacht")).toBe("Titel der Szene.");
  });

  it("removes the paragraph when the confirmed title is its own", () => {
    expect(splitAfter(paragraphDraft(), "Titel der Szene.")).toBe("Nachher.");
    // The panel trims its input: a padded copy is still the same title.
    expect(splitAfter(paragraphDraft(), "  Titel der Szene.  ")).toBe("Nachher.");
  });

  it("keeps the paragraph when the title is empty", () => {
    expect(splitAfter(paragraphDraft(), "")).toBe("Titel der Szene.\n\nNachher.");
  });

  it("still removes the `## ` marker, whatever the title says", () => {
    const marker: SceneSplitDraft = {
      source: "accelerator",
      defaultTitle: "",
      restoreBody: "",
      before: "Vorher.",
      after: "Nachher.",
      marker: true,
    };
    expect(splitAfter(marker, "Nacht")).toBe("Nachher.");
    expect(splitAfter(marker, "")).toBe("Nachher.");
  });

  it("restores the canonical block, not its plain text", async () => {
    // The replaced-title path must restore the same serialized block the
    // cleared-title path does: marks kept and a leading `-` still escaped.
    const styled = await mount("**Fett** und *kursiv*.");
    const styledDraft = splitDraftFromEditor(styled, "shortcut");
    expect(splitAfter(styledDraft!, "Nacht")).toBe("**Fett** und *kursiv*.");

    const leading = await mount("\\- eins");
    const leadingDraft = splitDraftFromEditor(leading, "shortcut");
    expect(splitAfter(leadingDraft!, "Nacht")).toBe("\\- eins");
  });
});

describe("the accelerator's state after Cancel", () => {
  it("the `## ` marker left in the body no longer fires the detector", async () => {
    const editor = await mount("\\##");
    const at = editor.state.doc.resolve(textPosition(editor, "##")).end();
    act(() => {
      editor.commands.insertContentAt(at, " ");
    });
    const end = editor.state.doc.resolve(textPosition(editor, "##")).end();
    // Cancel left the typed line literal ("## "); a further space is prose,
    // not a second command (the accelerator only fires on the empty `##`).
    expect(isSplitAcceleratorInput(editor.state, end, end, " ")).toBe(false);
  });
});

describe("the panel's shortcut hint", () => {
  it("names Cmd on Apple platforms and Ctrl elsewhere", () => {
    expect(splitShortcutLabel()).toBe("Ctrl");
    vi.stubGlobal("navigator", {
      userAgent: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15",
    });
    expect(splitShortcutLabel()).toBe("Cmd");
  });
});

describe("the cache surgery is idempotent", () => {
  it("a split that a refetch already reconciled is left untouched", () => {
    const a = sceneRow("a", 1);
    const b = sceneRow("b", 2);
    const split = sceneRow("a-split", 2);
    const reconciled = [a, split, { ...b, position: 3 }];
    expect(splitScenesInCache(reconciled, a, split)).toEqual(reconciled);
    // The first write inserts and shifts once.
    expect(splitScenesInCache([a, b], a, split)).toEqual([a, split, { ...b, position: 3 }]);
  });

  it("an undo whose created row a refetch already removed is left untouched", () => {
    const restored = sceneRow("a", 1, { body: "a restored" });
    const b = sceneRow("b", 2);
    const reconciled = [restored, b];
    expect(undoSplitScenesInCache(reconciled, restored, "a-split")).toEqual(reconciled);
    const withSplit = [sceneRow("a", 1), sceneRow("a-split", 2), { ...b, position: 3 }];
    expect(undoSplitScenesInCache(withSplit, restored, "a-split")).toEqual([restored, b]);
  });
});

describe("the panel copy names the title", () => {
  it("keeps the untitled placeholder honest in the preview", () => {
    expect(catalogText(de, "writing.workspace.split.preview")).toContain("{title}");
    expect(catalogText(de, "writing.workspace.split.previewCustomTitle")).toContain("{title}");
    expect(catalogText(de, "writing.workspace.split.titlePlaceholder").trim()).not.toBe("");
  });
});
