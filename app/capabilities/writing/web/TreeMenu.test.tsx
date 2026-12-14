// @vitest-environment jsdom
/**
 * The tree row's quick menu (W4 Task 13): the shelf quick menu's popover
 * discipline re-owned for the explorer's rows — the workspace drafts draw
 * no rename/delete affordance, so the established pattern applies (no
 * invented geometry). A non-modal dialog: the moreVert trigger opens the
 * eyebrow + two rows (edit/rename, delete), focus lands on the first row,
 * Escape returns to the trigger, an outside press closes without stealing
 * focus. The actions hand off to the page's dialogs (the menu closes; the
 * opener's id rides along so the dialog can return focus to the trigger).
 */
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { applyLocale } from "@shell/lib/locale";
import { catalogText, de } from "@shell/lib/test/catalogs";

import { TreeMenu } from "./TreeMenu";

function renderMenu(overrides: Partial<Parameters<typeof TreeMenu>[0]> = {}) {
  const props = {
    label: catalogText(de, "writing.workspace.tree.chapterOptions"),
    editLabel: catalogText(de, "writing.workspace.tree.rename"),
    onEdit: vi.fn(),
    onDelete: vi.fn(),
    ...overrides,
  };
  const utils = render(<TreeMenu {...props} />);
  return { ...utils, ...props };
}

beforeEach(() => {
  applyLocale("de");
});

afterEach(cleanup);

describe("the trigger", () => {
  it("is a labelled dialog trigger, closed at rest", () => {
    renderMenu();
    const trigger = screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.chapterOptions") });
    expect(trigger.getAttribute("aria-haspopup")).toBe("dialog");
    expect(trigger.getAttribute("aria-expanded")).toBe("false");
    // D3: the trigger's hit area measures the 24px floor, glyph aside.
    expect(trigger.className).toContain("h-6");
    expect(trigger.className).toContain("min-w-6");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("opens the menu and focuses the first row", () => {
    renderMenu();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.chapterOptions") }));
    const dialog = screen.getByRole("dialog");
    expect(dialog.getAttribute("aria-label")).toBe(catalogText(de, "writing.workspace.tree.chapterOptions"));
    const first = screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.rename") });
    expect(document.activeElement).toBe(first);
    expect(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.delete") })).toBeTruthy();
  });
});

describe("the open menu", () => {
  it("Arrow keys walk the rows with wrap; Home and End jump (the shared menu walk)", () => {
    renderMenu();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.chapterOptions") }));
    const edit = screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.rename") });
    const del = screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.delete") });
    expect(document.activeElement).toBe(edit);
    fireEvent.keyDown(document, { key: "ArrowDown" });
    expect(document.activeElement).toBe(del);
    fireEvent.keyDown(document, { key: "ArrowDown" });
    expect(document.activeElement).toBe(edit);
    fireEvent.keyDown(document, { key: "ArrowUp" });
    expect(document.activeElement).toBe(del);
    fireEvent.keyDown(document, { key: "Home" });
    expect(document.activeElement).toBe(edit);
    fireEvent.keyDown(document, { key: "End" });
    expect(document.activeElement).toBe(del);
  });

  it("ignores walk keys while focus stands outside the panel", () => {
    renderMenu();
    const trigger = screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.chapterOptions") });
    fireEvent.click(trigger);
    const edit = screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.rename") });
    expect(document.activeElement).toBe(edit);
    // Tabbing back out to the trigger frees the keys: the document
    // listener keeps listening while open, but the walk stands down
    // instead of cancelling the key and pulling focus back in.
    trigger.focus();
    expect(fireEvent.keyDown(document, { key: "ArrowDown" })).toBe(true);
    expect(document.activeElement).toBe(trigger);
    expect(fireEvent.keyDown(document, { key: "End" })).toBe(true);
    expect(document.activeElement).toBe(trigger);
    expect(screen.getByRole("dialog")).toBeTruthy();
  });

  it("the edit row hands off with the opener's id and closes the menu", () => {
    const props = renderMenu();
    const trigger = screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.chapterOptions") });
    fireEvent.click(trigger);
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.rename") }));
    expect(props.onEdit).toHaveBeenCalledTimes(1);
    // The opener id names the trigger — the dialog's focus return.
    const openerId = (props.onEdit as ReturnType<typeof vi.fn>).mock.calls[0]![0] as string;
    expect(document.getElementById(openerId)).toBe(trigger);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(props.onDelete).not.toHaveBeenCalled();
  });

  it("the delete row hands off the same way", () => {
    const props = renderMenu();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.chapterOptions") }));
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.delete") }));
    expect(props.onDelete).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("the scene's split row stands between edit and delete and hands off the opener", () => {
    const onSplit = vi.fn();
    const props = renderMenu({ onSplit });
    const trigger = screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.chapterOptions") });
    fireEvent.click(trigger);
    const dialog = screen.getByRole("dialog");
    const rows = within(dialog)
      .getAllByRole("button")
      .map((row) => row.textContent?.trim());
    expect(rows).toEqual([
      catalogText(de, "writing.workspace.tree.rename"),
      catalogText(de, "writing.workspace.tree.splitScene"),
      catalogText(de, "writing.workspace.tree.delete"),
    ]);
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.splitScene") }));
    expect(props.onSplit).toHaveBeenCalledTimes(1);
    expect(props.onSplit).toHaveBeenCalledWith();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("a menu without a split door carries no split row — the chapter's face", () => {
    renderMenu();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.chapterOptions") }));
    expect(screen.queryByRole("button", { name: catalogText(de, "writing.workspace.tree.splitScene") })).toBeNull();
  });

  it("Escape closes and returns focus to the trigger", () => {
    renderMenu();
    const trigger = screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.chapterOptions") });
    fireEvent.click(trigger);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });

  it("an outside press closes without stealing focus", () => {
    renderMenu();
    const trigger = screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.chapterOptions") });
    fireEvent.click(trigger);
    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).not.toBe(trigger);
  });

  it("a press inside the menu does not close it", () => {
    renderMenu();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.chapterOptions") }));
    fireEvent.mouseDown(screen.getByRole("dialog"));
    expect(screen.getByRole("dialog")).toBeTruthy();
  });

  it("the trigger toggles the menu closed again", () => {
    renderMenu();
    const trigger = screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.chapterOptions") });
    fireEvent.click(trigger);
    fireEvent.click(trigger);
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("the page's overlay report (#1012)", () => {
  it("reports closed on unmount — a tree swap cannot strand the page's flag", () => {
    const onOpenChange = vi.fn();
    const { unmount } = renderMenu({ onOpenChange });
    // Mount reports the resting state, opening reports true.
    expect(onOpenChange).toHaveBeenLastCalledWith(false);
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.chapterOptions") }));
    expect(onOpenChange).toHaveBeenLastCalledWith(true);
    // The portal unmounts with the row: the page must hear closed.
    unmount();
    expect(onOpenChange).toHaveBeenLastCalledWith(false);
  });
});
