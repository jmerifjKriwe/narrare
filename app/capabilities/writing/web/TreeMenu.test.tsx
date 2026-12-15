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
import { FOCUS } from "@shell/ui/card";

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
    // Task 9: the shared Menu owns the walk on the rows themselves (a
    // browser keydown targets the focused row), where the bespoke menu
    // listened on the document — the walk and its wraps are the same.
    fireEvent.keyDown(edit, { key: "ArrowDown" });
    expect(document.activeElement).toBe(del);
    fireEvent.keyDown(del, { key: "ArrowDown" });
    expect(document.activeElement).toBe(edit);
    fireEvent.keyDown(edit, { key: "ArrowUp" });
    expect(document.activeElement).toBe(del);
    fireEvent.keyDown(del, { key: "Home" });
    expect(document.activeElement).toBe(edit);
    fireEvent.keyDown(edit, { key: "End" });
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

describe("Task 9 pins — the trigger, panel and rows wear their exact faces (pre-swap)", () => {
  it("the trigger class is exact, closed and open — the 24px floor included", () => {
    renderMenu();
    const trigger = screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.chapterOptions") });
    expect(trigger.className).toBe(
      `flex h-6 min-w-6 shrink-0 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:text-foreground ${FOCUS} opacity-0 group-hover:opacity-100 group-focus-within:opacity-100`,
    );
    fireEvent.click(trigger);
    expect(trigger.className).toBe(
      `flex h-6 min-w-6 shrink-0 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:text-foreground ${FOCUS} opacity-100`,
    );
  });

  it("the panel and rows wear their exact strings; the panel portals to the body", () => {
    renderMenu({ onSplit: vi.fn() });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.chapterOptions") }));
    const dialog = screen.getByRole("dialog");
    expect(dialog.parentElement).toBe(document.body);
    expect(dialog.className).toBe(
      "z-50 rounded-[var(--radius-surface)] border border-outline-variant bg-surface-container-lowest p-1.5 shadow-overlay",
    );
    expect((dialog as HTMLElement).style.width).toBe("192px");
    expect((dialog as HTMLElement).style.position).toBe("fixed");
    // The eyebrow header.
    expect(within(dialog).getByText(catalogText(de, "writing.workspace.tree.chapterOptions")).className).toBe(
      "mb-1 border-b border-rule px-2.5 py-1 text-eyebrow font-semibold uppercase tracking-wider text-muted",
    );
    const rowFace =
      `flex w-full items-center gap-2.5 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-left text-label text-foreground transition-colors hover:bg-surface-container ${FOCUS}`;
    expect(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.rename") }).className).toBe(rowFace);
    expect(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.splitScene") }).className).toBe(rowFace);
    expect(screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.delete") }).className).toBe(
      `flex w-full items-center gap-2.5 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-left text-label text-danger transition-colors hover:bg-danger/10 ${FOCUS}`,
    );
  });
});

function rectOf(r: { top: number; bottom: number; left: number; right: number; width: number; height: number }): DOMRect {
  return { x: r.left, y: r.top, toJSON: () => ({}), ...r } as DOMRect;
}

function stubViewport(width: number, height: number) {
  const prevWidth = Object.getOwnPropertyDescriptor(window, "innerWidth");
  const prevHeight = Object.getOwnPropertyDescriptor(window, "innerHeight");
  Object.defineProperty(window, "innerWidth", { configurable: true, value: width });
  Object.defineProperty(window, "innerHeight", { configurable: true, value: height });
  return () => {
    if (prevWidth) Object.defineProperty(window, "innerWidth", prevWidth);
    else Reflect.deleteProperty(window, "innerWidth");
    if (prevHeight) Object.defineProperty(window, "innerHeight", prevHeight);
    else Reflect.deleteProperty(window, "innerHeight");
  };
}

/** Run one portal-geometry case against the live TreeMenu: a stubbed
 *  viewport, a stubbed trigger rect, and a 192x120 panel (rect + offsets,
 *  so the bespoke offsetHeight read and the shared rect read agree). */
function portalCase(triggerRect: { left: number; right: number; top: number; bottom: number; width: number; height: number }) {
  const restoreViewport = stubViewport(1000, 600);
  const prevOffsetHeight = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "offsetHeight");
  const prevOffsetWidth = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "offsetWidth");
  Object.defineProperty(HTMLElement.prototype, "offsetHeight", { configurable: true, get: () => 120 });
  Object.defineProperty(HTMLElement.prototype, "offsetWidth", { configurable: true, get: () => 192 });
  try {
    renderMenu();
    const trigger = screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.chapterOptions") });
    vi.spyOn(trigger, "getBoundingClientRect").mockReturnValue(rectOf(triggerRect));
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue(
      rectOf({ left: 0, right: 192, top: 0, bottom: 120, width: 192, height: 120 }),
    );
    fireEvent.click(trigger);
    return screen.getByRole("dialog") as HTMLElement;
  } finally {
    restoreViewport();
    if (prevOffsetHeight) Object.defineProperty(HTMLElement.prototype, "offsetHeight", prevOffsetHeight);
    else Reflect.deleteProperty(HTMLElement.prototype, "offsetHeight");
    if (prevOffsetWidth) Object.defineProperty(HTMLElement.prototype, "offsetWidth", prevOffsetWidth);
    else Reflect.deleteProperty(HTMLElement.prototype, "offsetWidth");
    vi.restoreAllMocks();
  }
}

describe("Task 9 pins — portal dock, clamp and flip numbers (pre-swap)", () => {
  it("docks under the trigger at the end anchor: left = right - 192, top = bottom + 4", () => {
    const panel = portalCase({ left: 100, right: 300, top: 100, bottom: 140, width: 200, height: 40 });
    expect(panel.style.left).toBe("108px");
    expect(panel.style.top).toBe("144px");
  });

  it("flips above the trigger near the bottom edge: top = trigger.top - 120 - 4", () => {
    const panel = portalCase({ left: 100, right: 300, top: 500, bottom: 540, width: 200, height: 40 });
    expect(panel.style.left).toBe("108px");
    expect(panel.style.top).toBe("376px");
  });

  it("clamps at the right viewport edge: left = innerWidth - 192 - 8", () => {
    const panel = portalCase({ left: 800, right: 1000, top: 100, bottom: 140, width: 200, height: 40 });
    expect(panel.style.left).toBe("800px");
    expect(panel.style.top).toBe("144px");
  });
});

describe("Task 9 — the sanctioned walk completion (§3c)", () => {
  it("ArrowDown on the trigger opens the menu and lands on the first row", () => {
    renderMenu();
    const trigger = screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.chapterOptions") });
    fireEvent.keyDown(trigger, { key: "ArrowDown" });
    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(document.activeElement).toBe(
      screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.rename") }),
    );
  });

  it("Tab from a row closes the menu onto the trigger (the browser then advances)", () => {
    renderMenu();
    const trigger = screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.chapterOptions") });
    fireEvent.click(trigger);
    const edit = screen.getByRole("button", { name: catalogText(de, "writing.workspace.tree.rename") });
    fireEvent.keyDown(edit, { key: "Tab" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });
});
