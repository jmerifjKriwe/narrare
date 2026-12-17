// @vitest-environment jsdom
/**
 * The shared Menu (Task 4, D6): the keyboard walk copied from TopBar and
 * IconRail — arrows wrap, Home/End jump, Enter/Space choose, Escape and
 * Tab close back onto the trigger, an outside press just closes.
 */
import { useState, type ReactNode } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Menu, type MenuEntry } from "./menu";

afterEach(cleanup);

function renderMenu(onSelect = vi.fn()) {
  render(
    <Menu
      label="Benutzermenü"
      triggerLabel="Menü öffnen"
      triggerContent={<span>du</span>}
      items={[
        { key: "a", label: "Alpha", onSelect: () => onSelect("a") },
        { key: "b", label: "Beta", disabled: true, onSelect: () => onSelect("b") },
        { key: "c", label: "Gamma", onSelect: () => onSelect("c") },
      ]}
    />,
  );
  return onSelect;
}

describe("Menu", () => {
  it("opens on trigger click, focuses the first row, Escape returns focus", () => {
    renderMenu();
    const trigger = screen.getByRole("button", { name: "Menü öffnen" });
    expect(trigger.getAttribute("aria-haspopup")).toBe("menu");
    expect(trigger.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(trigger);
    expect(trigger.getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByRole("menu", { name: "Benutzermenü" })).toBeTruthy();
    expect(document.activeElement).toBe(screen.getByRole("menuitem", { name: "Alpha" }));
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });

  it("ArrowDown skips the disabled row and wraps; ArrowUp wraps back", () => {
    renderMenu();
    fireEvent.click(screen.getByRole("button", { name: "Menü öffnen" }));
    const alpha = screen.getByRole("menuitem", { name: "Alpha" });
    const gamma = screen.getByRole("menuitem", { name: "Gamma" });
    fireEvent.keyDown(alpha, { key: "ArrowDown" });
    expect(document.activeElement).toBe(gamma);
    fireEvent.keyDown(gamma, { key: "ArrowDown" });
    expect(document.activeElement).toBe(alpha);
    fireEvent.keyDown(alpha, { key: "ArrowUp" });
    expect(document.activeElement).toBe(gamma);
  });

  it("Home and End jump to the ends of the enabled rows", () => {
    renderMenu();
    fireEvent.click(screen.getByRole("button", { name: "Menü öffnen" }));
    const alpha = screen.getByRole("menuitem", { name: "Alpha" });
    const gamma = screen.getByRole("menuitem", { name: "Gamma" });
    fireEvent.keyDown(alpha, { key: "End" });
    expect(document.activeElement).toBe(gamma);
    fireEvent.keyDown(gamma, { key: "Home" });
    expect(document.activeElement).toBe(alpha);
  });

  it("Enter chooses, closes and returns focus to the trigger", () => {
    const onSelect = renderMenu();
    fireEvent.click(screen.getByRole("button", { name: "Menü öffnen" }));
    fireEvent.keyDown(screen.getByRole("menuitem", { name: "Gamma" }), { key: "Enter" });
    expect(onSelect).toHaveBeenCalledWith("c");
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Menü öffnen" }));
  });

  it("Space chooses like Enter", () => {
    const onSelect = renderMenu();
    fireEvent.click(screen.getByRole("button", { name: "Menü öffnen" }));
    fireEvent.keyDown(screen.getByRole("menuitem", { name: "Alpha" }), { key: " " });
    expect(onSelect).toHaveBeenCalledWith("a");
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("Tab closes onto the trigger without trapping the page", () => {
    renderMenu();
    fireEvent.click(screen.getByRole("button", { name: "Menü öffnen" }));
    fireEvent.keyDown(screen.getByRole("menuitem", { name: "Alpha" }), { key: "Tab" });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Menü öffnen" }));
  });

  it("an outside press closes without stealing focus", () => {
    renderMenu();
    fireEvent.click(screen.getByRole("button", { name: "Menü öffnen" }));
    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("ArrowDown on the trigger opens the menu", () => {
    renderMenu();
    fireEvent.keyDown(screen.getByRole("button", { name: "Menü öffnen" }), { key: "ArrowDown" });
    expect(screen.getByRole("menu", { name: "Benutzermenü" })).toBeTruthy();
  });
});

type ConfirmSpec = {
  title: ReactNode;
  body?: ReactNode;
  confirmLabel: ReactNode;
  cancelLabel: ReactNode;
  onConfirm: () => void;
  closeOnConfirm?: boolean;
  initialFocus?: "confirm" | "cancel";
  busy?: boolean;
  busyLabel?: ReactNode;
  icon?: ReactNode;
};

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

describe("Menu extensions (busy, checked, expanded, content, roles)", () => {
  it("expanded entry: aria-expanded renders only on rows that carry it", () => {
    render(
      <Menu
        label="Aktionen"
        triggerLabel="Aktionen öffnen"
        triggerContent={<span>du</span>}
        items={[
          { key: "a", label: "Alpha", expanded: false },
          { key: "b", label: "Beta", expanded: true },
          { key: "c", label: "Gamma" },
        ]}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Aktionen öffnen" }));
    // Both states announce; a row without the prop stays clean.
    expect(screen.getByRole("menuitem", { name: "Alpha" }).getAttribute("aria-expanded")).toBe("false");
    expect(screen.getByRole("menuitem", { name: "Beta" }).getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByRole("menuitem", { name: "Gamma" }).getAttribute("aria-expanded")).toBeNull();
  });

  it("busy entry: disabled + aria-busy + spinner + busyLabel, skipped by the walk", () => {
    render(
      <Menu
        label="Aktionen"
        triggerLabel="Aktionen öffnen"
        triggerContent={<span>du</span>}
        items={[
          { key: "a", label: "Alpha" },
          { key: "b", label: "Beta", busy: true, busyLabel: "Beta läuft …", meta: "Bitte warten" },
          { key: "c", label: "Gamma", busy: true },
        ]}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Aktionen öffnen" }));
    const busyRow = screen.getByRole("menuitem", { name: /Beta läuft/ });
    expect((busyRow as HTMLButtonElement).disabled).toBe(true);
    expect(busyRow.getAttribute("aria-busy")).toBe("true");
    expect(busyRow.querySelector("span[aria-hidden='true']")).toBeTruthy();
    expect(busyRow.textContent).toContain("Bitte warten");
    const busyRow2 = screen.getByRole("menuitem", { name: /Gamma/ });
    expect(busyRow2.textContent).toContain("Gamma");
    expect(busyRow2.getAttribute("aria-busy")).toBe("true");
    const alpha = screen.getByRole("menuitem", { name: "Alpha" });
    fireEvent.keyDown(alpha, { key: "ArrowDown" });
    // Both busy rows skipped; only Alpha is enabled, so the walk wraps to it.
    expect(document.activeElement).toBe(alpha);
  });

  it("checked entry: menuitemradio + aria-checked + default check glyph; override wins", () => {
    render(
      <Menu
        label="Sprache"
        triggerLabel="Sprache öffnen"
        triggerContent={<span>DE</span>}
        items={[
          { key: "de", label: "Deutsch", checked: true },
          { key: "en", label: "English", checked: false },
        ]}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Sprache öffnen" }));
    const de = screen.getByRole("menuitemradio", { name: /Deutsch/ });
    expect(de.getAttribute("aria-checked")).toBe("true");
    expect(de.innerHTML).toContain("M3 8.5L6.5 12L13 4.5");
    const en = screen.getByRole("menuitemradio", { name: "English" });
    expect(en.getAttribute("aria-checked")).toBe("false");
    expect(en.querySelector("svg")).toBeNull();
    cleanup();
    render(
      <Menu
        label="Sprache"
        triggerLabel="Sprache öffnen"
        triggerContent={<span>DE</span>}
        checkedIndicator={<span>chosen-mark</span>}
        items={[{ key: "de", label: "Deutsch", checked: true }]}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Sprache öffnen" }));
    const overridden = screen.getByRole("menuitemradio", { name: /Deutsch/ });
    expect(overridden.textContent).toContain("chosen-mark");
    expect(overridden.querySelector("svg")).toBeNull();
  });

  it("refCb receives the row node", () => {
    const refCb = vi.fn();
    render(
      <Menu
        label="Aktionen"
        triggerLabel="Aktionen öffnen"
        triggerContent={<span>du</span>}
        items={[
          { key: "a", label: "Alpha", refCb },
          { key: "b", label: "Beta" },
        ]}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Aktionen öffnen" }));
    const alpha = screen.getByRole("menuitem", { name: "Alpha" });
    expect(refCb).toHaveBeenCalledWith(alpha);
  });

  it("bare content entry renders its node with no wrapper classes and is skipped by the walk", () => {
    render(
      <Menu
        label="Aktionen"
        triggerLabel="Aktionen öffnen"
        triggerContent={<span>du</span>}
        items={[
          { key: "a", label: "Alpha" },
          { type: "content", key: "note", content: <p className="bare-note">Ein Hinweis</p> },
          { key: "b", label: "Beta" },
        ]}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Aktionen öffnen" }));
    const panel = screen.getByRole("menu", { name: "Aktionen" });
    const note = screen.getByText("Ein Hinweis");
    expect(note.className).toBe("bare-note");
    expect(note.parentElement).toBe(panel);
    const alpha = screen.getByRole("menuitem", { name: "Alpha" });
    fireEvent.keyDown(alpha, { key: "ArrowDown" });
    expect(document.activeElement).toBe(screen.getByRole("menuitem", { name: "Beta" }));
  });

  it("role=dialog: trigger aria-haspopup=dialog, panel role=dialog, rows carry no menuitem", () => {
    render(
      <Menu
        role="dialog"
        label="Buch-Optionen"
        triggerLabel="Optionen öffnen"
        triggerId="trig-1"
        triggerTitle="Optionen-Titel"
        triggerContent={<span>du</span>}
        items={[
          { key: "a", label: "Alpha", checked: true },
          { key: "b", label: "Beta" },
        ]}
      />,
    );
    const trigger = screen.getByRole("button", { name: "Optionen öffnen" });
    expect(trigger.getAttribute("aria-haspopup")).toBe("dialog");
    expect(trigger.id).toBe("trig-1");
    expect(trigger.getAttribute("title")).toBe("Optionen-Titel");
    fireEvent.click(trigger);
    expect(screen.getByRole("dialog", { name: "Buch-Optionen" })).toBeTruthy();
    expect(screen.queryByRole("menu")).toBeNull();
    expect(screen.queryAllByRole("menuitem")).toHaveLength(0);
    expect(screen.queryAllByRole("menuitemradio")).toHaveLength(0);
    expect(screen.getByText("Alpha").closest("button")?.getAttribute("role")).toBeNull();
  });

  it("closeDisabled blocks Escape, outside press and trigger-toggle; item select still fires but the menu stays open", () => {
    const onSelect = vi.fn();
    render(
      <Menu
        label="Aktionen"
        triggerLabel="Aktionen öffnen"
        triggerContent={<span>du</span>}
        closeDisabled
        items={[
          { key: "a", label: "Alpha", onSelect },
          { key: "b", label: "Beta" },
        ]}
      />,
    );
    const trigger = screen.getByRole("button", { name: "Aktionen öffnen" });
    fireEvent.click(trigger);
    expect(screen.getByRole("menu")).toBeTruthy();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.getByRole("menu")).toBeTruthy();
    fireEvent.mouseDown(document.body);
    expect(screen.getByRole("menu")).toBeTruthy();
    fireEvent.click(trigger);
    expect(screen.getByRole("menu")).toBeTruthy();
    const alpha = screen.getByRole("menuitem", { name: "Alpha" });
    alpha.focus();
    fireEvent.click(alpha);
    expect(onSelect).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("menu")).toBeTruthy();
    expect(document.activeElement).toBe(alpha);
  });

  it("keepOpenOnSelect: select fires, menu stays open, focus stays on the row; a default row closes onto the trigger", () => {
    const onExport = vi.fn();
    const onDuplicate = vi.fn();
    render(
      <Menu
        label="Aktionen"
        triggerLabel="Aktionen öffnen"
        triggerContent={<span>du</span>}
        items={[
          { key: "export", label: "Exportieren", keepOpenOnSelect: true, onSelect: onExport },
          { key: "duplicate", label: "Duplizieren", onSelect: onDuplicate },
        ]}
      />,
    );
    const trigger = screen.getByRole("button", { name: "Aktionen öffnen" });
    fireEvent.click(trigger);
    const exportRow = screen.getByRole("menuitem", { name: "Exportieren" });
    exportRow.focus();
    fireEvent.click(exportRow);
    expect(onExport).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("menu")).toBeTruthy();
    expect(document.activeElement).toBe(exportRow);
    fireEvent.click(screen.getByRole("menuitem", { name: "Duplizieren" }));
    expect(onDuplicate).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });

  it("focus-loss: the focused row becoming disabled (then busy) moves focus to the trigger", () => {
    const menuPage = (alphaDisabled: boolean, alphaBusy: boolean) => (
      <Menu
        label="Aktionen"
        triggerLabel="Aktionen öffnen"
        triggerContent={<span>du</span>}
        items={[
          { key: "a", label: "Alpha", disabled: alphaDisabled, busy: alphaBusy },
          { key: "b", label: "Beta" },
        ]}
      />
    );
    const { rerender } = render(menuPage(false, false));
    fireEvent.click(screen.getByRole("button", { name: "Aktionen öffnen" }));
    const trigger = screen.getByRole("button", { name: "Aktionen öffnen" });
    expect(document.activeElement).toBe(screen.getByRole("menuitem", { name: "Alpha" }));
    rerender(menuPage(true, false));
    expect(document.activeElement).toBe(trigger);
    rerender(menuPage(false, false));
    screen.getByRole("menuitem", { name: "Alpha" }).focus();
    expect(document.activeElement).toBe(screen.getByRole("menuitem", { name: "Alpha" }));
    rerender(menuPage(false, true));
    expect(document.activeElement).toBe(trigger);
  });

  it("triggerDisabled: aria-disabled, stays focusable, activation guarded", () => {
    render(
      <Menu
        label="Aktionen"
        triggerLabel="Aktionen öffnen"
        triggerContent={<span>du</span>}
        triggerDisabled
        items={[{ key: "a", label: "Alpha" }]}
      />,
    );
    const trigger = screen.getByRole("button", { name: "Aktionen öffnen" }) as HTMLButtonElement;
    expect(trigger.getAttribute("aria-disabled")).toBe("true");
    expect(trigger.disabled).toBe(false);
    expect(trigger.className).toContain("cursor-not-allowed opacity-50");
    trigger.focus();
    expect(document.activeElement).toBe(trigger);
    fireEvent.click(trigger);
    expect(screen.queryByRole("menu")).toBeNull();
    fireEvent.keyDown(trigger, { key: "ArrowDown" });
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("showTriggerIndicator={false} drops the chevron", () => {
    const { rerender } = render(
      <Menu
        label="Aktionen"
        triggerLabel="Aktionen öffnen"
        triggerContent={<span>du</span>}
        items={[{ key: "a", label: "Alpha" }]}
      />,
    );
    const trigger = screen.getByRole("button", { name: "Aktionen öffnen" });
    expect(trigger.querySelector("svg")).toBeTruthy();
    rerender(
      <Menu
        label="Aktionen"
        triggerLabel="Aktionen öffnen"
        triggerContent={<span>du</span>}
        showTriggerIndicator={false}
        items={[{ key: "a", label: "Alpha" }]}
      />,
    );
    expect(screen.getByRole("button", { name: "Aktionen öffnen" }).querySelector("svg")).toBeNull();
  });

  it("state-function slots: trigger fn sees open (whole string), item fn sees key/index/active/checked/busy/disabled (whole string)", () => {
    const triggerFn = vi.fn(({ open }: { open: boolean }) => (open ? "trig-open" : "trig-closed"));
    const itemFn = vi.fn((s: { key: string; index: number; active?: boolean; checked?: boolean; busy?: boolean; disabled?: boolean }) => `row-${s.key}`);
    render(
      <Menu
        label="Aktionen"
        triggerLabel="Aktionen öffnen"
        triggerContent={<span>du</span>}
        triggerClassName={triggerFn}
        itemClassName={itemFn}
        items={[
          { key: "a", label: "Alpha", active: true, checked: true },
          { key: "b", label: "Beta", busy: true },
          { key: "c", label: "Gamma", disabled: true },
        ]}
      />,
    );
    const trigger = screen.getByRole("button", { name: "Aktionen öffnen" });
    expect(trigger.className).toBe("trig-closed");
    expect(triggerFn).toHaveBeenCalledWith({ open: false });
    fireEvent.click(trigger);
    expect(triggerFn).toHaveBeenCalledWith({ open: true });
    expect(screen.getByRole("button", { name: "Aktionen öffnen" }).className).toBe("trig-open");
    expect(itemFn).toHaveBeenCalledWith(expect.objectContaining({ key: "a", index: 0, active: true, checked: true }));
    expect(itemFn).toHaveBeenCalledWith(expect.objectContaining({ key: "b", index: 1, busy: true }));
    expect(itemFn).toHaveBeenCalledWith(expect.objectContaining({ key: "c", index: 2, disabled: true }));
    expect(screen.getByRole("menuitemradio", { name: /Alpha/ }).className).toBe("row-a");
  });

  it("string trigger replacement appends the disabled suffix", () => {
    render(
      <Menu
        label="Aktionen"
        triggerLabel="Aktionen öffnen"
        triggerContent={<span>du</span>}
        triggerClassName="my-trigger"
        triggerDisabled
        panelClassName="my-panel"
        itemClassName="my-row"
        items={[
          { key: "a", label: "Alpha" },
          { key: "c", label: "Gamma", disabled: true },
        ]}
      />,
    );
    const trigger = screen.getByRole("button", { name: "Aktionen öffnen" });
    expect(trigger.className).toBe("my-trigger cursor-not-allowed opacity-50");
    fireEvent.click(trigger);
    // triggerDisabled guards activation, so open via rerender-free path: menu stays closed.
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("string item/panel replacements win wholesale once open (controlled)", () => {
    render(
      <Menu
        label="Aktionen"
        triggerLabel="Aktionen öffnen"
        triggerContent={<span>du</span>}
        open
        panelClassName="my-panel"
        itemClassName="my-row"
        items={[
          { key: "a", label: "Alpha" },
          { key: "c", label: "Gamma", disabled: true },
        ]}
      />,
    );
    const panel = screen.getByRole("menu", { name: "Aktionen" });
    expect(panel.className).toBe("my-panel");
    expect(screen.getByRole("menuitem", { name: "Alpha" }).className).toBe("my-row");
    expect(screen.getByRole("menuitem", { name: "Gamma" }).className).toBe("my-row cursor-not-allowed opacity-50");
  });

  it("separator/header/meta/wrapper replacement strings", () => {
    render(
      <Menu
        label="Aktionen"
        triggerLabel="Aktionen öffnen"
        triggerContent={<span>du</span>}
        wrapperClassName="wrap-x"
        separatorClassName="sep-x"
        headerEntryClassName="head-x"
        metaClassName="meta-x"
        items={[
          { type: "header", key: "h", content: "kopf" },
          { key: "a", label: "Alpha", meta: "meta-a" },
          { type: "separator", key: "s" },
        ]}
      />,
    );
    expect(document.body.querySelector(".wrap-x")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Aktionen öffnen" }));
    expect(screen.getByText("kopf").className).toBe("head-x");
    expect(screen.getByText("meta-a").className).toBe("meta-x");
    expect(screen.getByRole("separator").className).toBe("sep-x");
  });

  it("panelStyle is applied to the non-portal panel", () => {
    render(
      <Menu
        label="Aktionen"
        triggerLabel="Aktionen öffnen"
        triggerContent={<span>du</span>}
        panelStyle={{ width: "256px", left: 12 }}
        items={[{ key: "a", label: "Alpha" }]}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Aktionen öffnen" }));
    const panel = screen.getByRole("menu", { name: "Aktionen" }) as HTMLElement;
    expect(panel.style.width).toBe("256px");
    expect(panel.style.left).toBe("12px");
  });
});

describe("Menu staged confirm", () => {
  function stagedMenu(confirm: ConfirmSpec, extra: { onSelect?: () => void; cancelFn?: (s: { busy: boolean }) => string; confirmFn?: (s: { busy: boolean }) => string } = {}) {
    const items: MenuEntry[] = [
      { key: "archive", label: "Archivieren", confirm },
      { key: "other", label: "Other", ...(extra.onSelect ? { onSelect: extra.onSelect } : {}) },
    ];
    return render(
      <Menu
        label="Buch-Optionen"
        triggerLabel="Optionen öffnen"
        triggerContent={<span>du</span>}
        stageClassName="stage-x"
        stageDoorsClassName="doors-x"
        cancelClassName={extra.cancelFn ?? "cancel-door"}
        confirmClassName={extra.confirmFn ?? "confirm-door"}
        items={items}
      />,
    );
  }

  function baseConfirm(onConfirm: () => void, extra: Partial<ConfirmSpec> = {}): ConfirmSpec {
    return {
      icon: <span>roundel-icon</span>,
      title: <h4>Stage title</h4>,
      body: <p>Stage body</p>,
      confirmLabel: "Ja, archivieren",
      cancelLabel: "Abbrechen",
      onConfirm,
      ...extra,
    };
  }

  it("structure: icon beside one block wrapper holding title over body; doors in the doors row; focus lands on confirm by default", () => {
    stagedMenu(baseConfirm(vi.fn()));
    fireEvent.click(screen.getByRole("button", { name: "Optionen öffnen" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Archivieren" }));
    const icon = screen.getByText("roundel-icon");
    const title = screen.getByText("Stage title");
    const body = screen.getByText("Stage body");
    expect(title.parentElement).toBe(body.parentElement);
    expect(icon.parentElement?.className).toBe("stage-x");
    expect(icon.parentElement).toBe(title.parentElement?.parentElement);
    const confirmDoor = screen.getByRole("button", { name: "Ja, archivieren" });
    const cancelDoor = screen.getByRole("button", { name: "Abbrechen" });
    expect(cancelDoor.parentElement?.className).toBe("doors-x");
    expect(confirmDoor.className).toBe("confirm-door");
    expect(cancelDoor.className).toBe("cancel-door");
    expect(document.activeElement).toBe(confirmDoor);
  });

  it("Cancel returns to the list and refocuses the originating item", () => {
    stagedMenu(baseConfirm(vi.fn()));
    fireEvent.click(screen.getByRole("button", { name: "Optionen öffnen" }));
    const archiveRow = screen.getByRole("menuitem", { name: "Archivieren" });
    fireEvent.click(archiveRow);
    fireEvent.click(screen.getByRole("button", { name: "Abbrechen" }));
    expect(screen.getByRole("menuitem", { name: "Archivieren" })).toBeTruthy();
    expect(document.activeElement).toBe(screen.getByRole("menuitem", { name: "Archivieren" }));
  });

  it("Cancel with the originating row disabled while the stage stood falls back to the trigger", () => {
    const onConfirm = vi.fn();
    const { rerender } = stagedMenu(baseConfirm(onConfirm));
    const trigger = screen.getByRole("button", { name: "Optionen öffnen" });
    fireEvent.click(trigger);
    fireEvent.click(screen.getByRole("menuitem", { name: "Archivieren" }));
    expect(screen.getByRole("button", { name: "Abbrechen" })).toBeTruthy();
    rerender(
      <Menu
        label="Buch-Optionen"
        triggerLabel="Optionen öffnen"
        triggerContent={<span>du</span>}
        stageClassName="stage-x"
        stageDoorsClassName="doors-x"
        cancelClassName="cancel-door"
        confirmClassName="confirm-door"
        items={[
          { key: "archive", label: "Archivieren", disabled: true, confirm: baseConfirm(onConfirm) },
          { key: "other", label: "Other" },
        ]}
      />,
    );
    const archiveRow = screen.queryByRole("menuitem", { name: "Archivieren" });
    // The stage still stands; the row behind it is disabled now.
    fireEvent.click(screen.getByRole("button", { name: "Abbrechen" }));
    expect(archiveRow).toBeNull();
    expect(screen.getByRole("menuitem", { name: "Archivieren" })).toBeTruthy();
    expect((screen.getByRole("menuitem", { name: "Archivieren" }) as HTMLButtonElement).disabled).toBe(true);
    expect(document.activeElement).toBe(trigger);
  });

  it("Escape in stage returns to the list without closing", () => {
    stagedMenu(baseConfirm(vi.fn()));
    fireEvent.click(screen.getByRole("button", { name: "Optionen öffnen" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Archivieren" }));
    expect(screen.getByRole("button", { name: "Ja, archivieren" })).toBeTruthy();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.getByRole("menu")).toBeTruthy();
    expect(screen.getByRole("menuitem", { name: "Archivieren" })).toBeTruthy();
    expect(document.activeElement).toBe(screen.getByRole("menuitem", { name: "Archivieren" }));
  });

  it("Confirm closes by default and returns focus to the trigger; onSelect of the item is not called", () => {
    const onConfirm = vi.fn();
    const onSelect = vi.fn();
    stagedMenu(baseConfirm(onConfirm), { onSelect });
    const trigger = screen.getByRole("button", { name: "Optionen öffnen" });
    fireEvent.click(trigger);
    fireEvent.click(screen.getByRole("menuitem", { name: "Archivieren" }));
    fireEvent.click(screen.getByRole("button", { name: "Ja, archivieren" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
    expect(onSelect).not.toHaveBeenCalled();
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });

  it("closeOnConfirm={false} keeps the stage open after onConfirm (caller-owned busy close)", () => {
    const onConfirm = vi.fn();
    stagedMenu(baseConfirm(onConfirm, { closeOnConfirm: false }));
    fireEvent.click(screen.getByRole("button", { name: "Optionen öffnen" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Archivieren" }));
    fireEvent.click(screen.getByRole("button", { name: "Ja, archivieren" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: "Ja, archivieren" })).toBeTruthy();
  });

  it("initialFocus=cancel lands focus on the cancel door", () => {
    stagedMenu(baseConfirm(vi.fn(), { initialFocus: "cancel" }));
    fireEvent.click(screen.getByRole("button", { name: "Optionen öffnen" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Archivieren" }));
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Abbrechen" }));
  });

  it("confirm.busy keeps the stage, disables both doors, spinner + busyLabel on the confirm door, door fns see busy", () => {
    const onConfirm = vi.fn();
    const cancelFn = vi.fn(({ busy }: { busy: boolean }) => (busy ? "cancel-busy" : "cancel-idle"));
    const confirmFn = vi.fn(({ busy }: { busy: boolean }) => (busy ? "confirm-busy" : "confirm-idle"));
    const { rerender } = stagedMenu(baseConfirm(onConfirm), { cancelFn, confirmFn });
    fireEvent.click(screen.getByRole("button", { name: "Optionen öffnen" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Archivieren" }));
    expect(cancelFn).toHaveBeenCalledWith({ busy: false });
    expect(confirmFn).toHaveBeenCalledWith({ busy: false });
    rerender(
      <Menu
        label="Buch-Optionen"
        triggerLabel="Optionen öffnen"
        triggerContent={<span>du</span>}
        stageClassName="stage-x"
        stageDoorsClassName="doors-x"
        cancelClassName={cancelFn}
        confirmClassName={confirmFn}
        items={[
          { key: "archive", label: "Archivieren", confirm: baseConfirm(onConfirm, { busy: true, busyLabel: "Archivieren läuft …" }) },
          { key: "other", label: "Other" },
        ]}
      />,
    );
    const confirmDoor = screen.getByRole("button", { name: /Archivieren läuft/ }) as HTMLButtonElement;
    const cancelDoor = screen.getByRole("button", { name: "Abbrechen" }) as HTMLButtonElement;
    expect(confirmDoor.disabled).toBe(true);
    expect(cancelDoor.disabled).toBe(true);
    expect(confirmDoor.querySelector("span[aria-hidden='true']")).toBeTruthy();
    expect(confirmDoor.className).toBe("confirm-busy");
    expect(cancelDoor.className).toBe("cancel-busy");
    expect(confirmFn).toHaveBeenCalledWith({ busy: true });
    expect(cancelFn).toHaveBeenCalledWith({ busy: true });
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.getByRole("button", { name: /Archivieren läuft/ })).toBeTruthy();
    fireEvent.mouseDown(document.body);
    expect(screen.getByRole("button", { name: /Archivieren läuft/ })).toBeTruthy();
    expect((screen.getByRole("button", { name: "Abbrechen" }) as HTMLButtonElement).disabled).toBe(true);
    rerender(
      <Menu
        label="Buch-Optionen"
        triggerLabel="Optionen öffnen"
        triggerContent={<span>du</span>}
        stageClassName="stage-x"
        stageDoorsClassName="doors-x"
        cancelClassName={cancelFn}
        confirmClassName={confirmFn}
        items={[
          { key: "archive", label: "Archivieren", confirm: baseConfirm(onConfirm) },
          { key: "other", label: "Other" },
        ]}
      />,
    );
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.getByRole("menuitem", { name: "Archivieren" })).toBeTruthy();
    expect(screen.queryByText("Stage title")).toBeNull();
  });
});

describe("Menu controlled open/stage", () => {
  it("controlled open: onOpenChange sequence; caller state wins", () => {
    const onOpenChange = vi.fn();
    const { rerender } = render(
      <Menu
        label="Aktionen"
        triggerLabel="Aktionen öffnen"
        triggerContent={<span>du</span>}
        open={false}
        onOpenChange={onOpenChange}
        items={[{ key: "a", label: "Alpha" }]}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Aktionen öffnen" }));
    expect(onOpenChange).toHaveBeenCalledTimes(1);
    expect(onOpenChange).toHaveBeenLastCalledWith(true);
    expect(screen.queryByRole("menu")).toBeNull();
    rerender(
      <Menu
        label="Aktionen"
        triggerLabel="Aktionen öffnen"
        triggerContent={<span>du</span>}
        open={true}
        onOpenChange={onOpenChange}
        items={[{ key: "a", label: "Alpha" }]}
      />,
    );
    expect(screen.getByRole("menu")).toBeTruthy();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onOpenChange).toHaveBeenLastCalledWith(false);
  });

  it("uncontrolled with onOpenChange reports the open/close sequence", () => {
    const onOpenChange = vi.fn();
    render(
      <Menu
        label="Aktionen"
        triggerLabel="Aktionen öffnen"
        triggerContent={<span>du</span>}
        onOpenChange={onOpenChange}
        items={[{ key: "a", label: "Alpha" }]}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Aktionen öffnen" }));
    expect(screen.getByRole("menu")).toBeTruthy();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onOpenChange.mock.calls).toEqual([[true], [false]]);
  });

  it("controlled stage: parent sets stagedConfirmKey and the panel opens at the stage; panelClassName switches by stage", () => {
    function Harness() {
      const [open, setOpen] = useState(false);
      const [stage, setStage] = useState<string | null>(null);
      return (
        <>
          <button
            type="button"
            onClick={() => {
              setStage("archive");
              setOpen(true);
            }}
          >
            retry-archive
          </button>
          <Menu
            role="dialog"
            label="Buch-Optionen"
            triggerLabel="Optionen öffnen"
            triggerContent={<span>du</span>}
            open={open}
            onOpenChange={setOpen}
            stagedConfirmKey={stage}
            onStagedConfirmKeyChange={setStage}
            panelClassName={stage ? "panel-stage" : "panel-list"}
            items={[
              {
                key: "archive",
                label: "Archivieren",
                confirm: {
                  title: <span>Stage title</span>,
                  body: <span>Stage body</span>,
                  confirmLabel: "Ja, archivieren",
                  cancelLabel: "Abbrechen",
                  onConfirm: () => {},
                },
              },
              { key: "other", label: "Other" },
            ]}
          />
        </>
      );
    }
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "retry-archive" }));
    const panel = screen.getByRole("dialog", { name: "Buch-Optionen" });
    expect(panel.className).toBe("panel-stage");
    expect(screen.getByText("Stage title")).toBeTruthy();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Ja, archivieren" }));
    fireEvent.click(screen.getByRole("button", { name: "Abbrechen" }));
    expect(screen.getByRole("dialog", { name: "Buch-Optionen" }).className).toBe("panel-list");
    expect(screen.queryByText("Stage title")).toBeNull();
    expect(screen.getByText("Archivieren")).toBeTruthy();
  });
});

describe("Menu portal", () => {
  it("portal below: flips above a bottom-edge trigger (align end dock), panelStyle width survives, press inside does not close", () => {
    const restoreViewport = stubViewport(1000, 600);
    try {
      render(
        <Menu
          portal
          align="end"
          label="Optionen"
          triggerLabel="Optionen öffnen"
          triggerId="trig"
          triggerContent={<span>du</span>}
          panelStyle={{ width: "192px" }}
          items={[
            { key: "a", label: "Alpha" },
            { key: "b", label: "Beta" },
          ]}
        />,
      );
      const trigger = screen.getByRole("button", { name: "Optionen öffnen" });
      vi.spyOn(trigger, "getBoundingClientRect").mockReturnValue(
        rectOf({ left: 100, right: 300, top: 500, bottom: 540, width: 200, height: 40 }),
      );
      vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue(
        rectOf({ left: 0, right: 150, top: 0, bottom: 120, width: 150, height: 120 }),
      );
      fireEvent.click(trigger);
      const panel = screen.getByRole("menu", { name: "Optionen" }) as HTMLElement;
      expect(panel.parentElement).toBe(document.body);
      expect(panel.style.position).toBe("fixed");
      // end anchor: left = trigger.right - panelWidth = 300 - 150; flip: 500 - 4 - 120.
      expect(panel.style.left).toBe("150px");
      expect(panel.style.top).toBe("376px");
      expect(panel.style.width).toBe("192px");
      fireEvent.mouseDown(screen.getByRole("menuitem", { name: "Alpha" }));
      expect(screen.getByRole("menu", { name: "Optionen" })).toBeTruthy();
      fireEvent.mouseDown(document.body);
      expect(screen.queryByRole("menu")).toBeNull();
    } finally {
      restoreViewport();
      vi.restoreAllMocks();
    }
  });

  it("portal below start anchor, no flip, and scroll/resize re-measure updates position", () => {
    const restoreViewport = stubViewport(1000, 600);
    try {
      let trigRect = { left: 10, right: 110, top: 100, bottom: 140, width: 100, height: 40 };
      render(
        <Menu
          portal
          label="Optionen"
          triggerLabel="Optionen öffnen"
          triggerId="trig"
          triggerContent={<span>du</span>}
          items={[{ key: "a", label: "Alpha" }]}
        />,
      );
      const trigger = screen.getByRole("button", { name: "Optionen öffnen" });
      vi.spyOn(trigger, "getBoundingClientRect").mockImplementation(() => rectOf(trigRect));
      vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue(
        rectOf({ left: 0, right: 150, top: 0, bottom: 120, width: 150, height: 120 }),
      );
      fireEvent.click(trigger);
      let panel = screen.getByRole("menu", { name: "Optionen" }) as HTMLElement;
      expect(panel.style.left).toBe("10px");
      expect(panel.style.top).toBe("144px");
      trigRect = { left: 100, right: 300, top: 500, bottom: 540, width: 200, height: 40 };
      fireEvent.resize(window);
      panel = screen.getByRole("menu", { name: "Optionen" }) as HTMLElement;
      expect(panel.style.left).toBe("100px");
      expect(panel.style.top).toBe("376px");
    } finally {
      restoreViewport();
      vi.restoreAllMocks();
    }
  });

  it("portal right: docked beside the trigger (portalGap) and clamped vertically into the viewport", () => {
    const restoreViewport = stubViewport(1000, 600);
    try {
      render(
        <Menu
          portal
          portalPlacement="right"
          portalGap={10}
          label="Optionen"
          triggerLabel="Optionen öffnen"
          triggerId="trig"
          triggerContent={<span>du</span>}
          items={[{ key: "a", label: "Alpha" }]}
        />,
      );
      const trigger = screen.getByRole("button", { name: "Optionen öffnen" });
      vi.spyOn(trigger, "getBoundingClientRect").mockReturnValue(
        rectOf({ left: 40, right: 80, top: 500, bottom: 540, width: 40, height: 40 }),
      );
      vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue(
        rectOf({ left: 0, right: 240, top: 0, bottom: 200, width: 240, height: 200 }),
      );
      fireEvent.click(trigger);
      const panel = screen.getByRole("menu", { name: "Optionen" }) as HTMLElement;
      expect(panel.style.left).toBe("90px");
      // top clamped: min(500, 600 - 8 - 200) = 392.
      expect(panel.style.top).toBe("392px");
    } finally {
      restoreViewport();
      vi.restoreAllMocks();
    }
  });
  it("portal right: left clamped at the right viewport edge (panel right edge <= innerWidth - 8)", () => {
    const restoreViewport = stubViewport(1000, 600);
    try {
      render(
        <Menu
          portal
          portalPlacement="right"
          label="Optionen"
          triggerLabel="Optionen öffnen"
          triggerId="trig"
          triggerContent={<span>du</span>}
          items={[{ key: "a", label: "Alpha" }]}
        />,
      );
      const trigger = screen.getByRole("button", { name: "Optionen öffnen" });
      vi.spyOn(trigger, "getBoundingClientRect").mockReturnValue(
        rectOf({ left: 910, right: 950, top: 100, bottom: 140, width: 40, height: 40 }),
      );
      vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue(
        rectOf({ left: 0, right: 240, top: 0, bottom: 200, width: 240, height: 200 }),
      );
      fireEvent.click(trigger);
      const panel = screen.getByRole("menu", { name: "Optionen" }) as HTMLElement;
      // Raw dock left would be 950 + 4; clamped to 1000 - 8 - 240 = 752.
      expect(panel.style.left).toBe("752px");
      expect(panel.style.top).toBe("100px");
    } finally {
      restoreViewport();
      vi.restoreAllMocks();
    }
  });
});
describe("Menu fix round (review)", () => {
  function confirmSpec(extra: Partial<ConfirmSpec> = {}): ConfirmSpec {
    return {
      icon: <span>roundel-icon</span>,
      title: <h4>Stage title</h4>,
      body: <p>Stage body</p>,
      confirmLabel: "Ja, archivieren",
      cancelLabel: "Abbrechen",
      onConfirm: vi.fn(),
      ...extra,
    };
  }

  it("I1: stage doors walk [cancel, confirm] with wrap and Home/End; Tab in stage does not close", () => {
    render(
      <Menu
        label="Buch-Optionen"
        triggerLabel="Optionen öffnen"
        triggerContent={<span>du</span>}
        items={[
          { key: "archive", label: "Archivieren", confirm: confirmSpec() },
          { key: "other", label: "Other" },
        ]}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Optionen öffnen" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Archivieren" }));
    const confirmDoor = screen.getByRole("button", { name: "Ja, archivieren" });
    const cancelDoor = screen.getByRole("button", { name: "Abbrechen" });
    expect(document.activeElement).toBe(confirmDoor);
    fireEvent.keyDown(confirmDoor, { key: "ArrowDown" });
    expect(document.activeElement).toBe(cancelDoor);
    fireEvent.keyDown(cancelDoor, { key: "ArrowDown" });
    expect(document.activeElement).toBe(confirmDoor);
    fireEvent.keyDown(confirmDoor, { key: "ArrowUp" });
    expect(document.activeElement).toBe(cancelDoor);
    fireEvent.keyDown(cancelDoor, { key: "ArrowUp" });
    expect(document.activeElement).toBe(confirmDoor);
    fireEvent.keyDown(confirmDoor, { key: "Home" });
    expect(document.activeElement).toBe(cancelDoor);
    fireEvent.keyDown(cancelDoor, { key: "End" });
    expect(document.activeElement).toBe(confirmDoor);
    fireEvent.keyDown(confirmDoor, { key: "Tab" });
    expect(screen.getByRole("menu")).toBeTruthy();
    expect(screen.getByText("Stage title")).toBeTruthy();
  });

  it("M5a: Tab on a list row under closeDisabled is held (menu stays, focus stays)", () => {
    render(
      <Menu
        label="Aktionen"
        triggerLabel="Aktionen öffnen"
        triggerContent={<span>du</span>}
        closeDisabled
        items={[
          { key: "a", label: "Alpha" },
          { key: "b", label: "Beta" },
        ]}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Aktionen öffnen" }));
    const alpha = screen.getByRole("menuitem", { name: "Alpha" });
    alpha.focus();
    fireEvent.keyDown(alpha, { key: "Tab" });
    expect(screen.getByRole("menu")).toBeTruthy();
    expect(document.activeElement).toBe(alpha);
  });

  it("M5b: trigger toggle is ignored while a busy confirm stage stands", () => {
    render(
      <Menu
        label="Buch-Optionen"
        triggerLabel="Optionen öffnen"
        triggerContent={<span>du</span>}
        items={[
          {
            key: "archive",
            label: "Archivieren",
            confirm: confirmSpec({ busy: true, busyLabel: "Archivieren läuft …", closeOnConfirm: false }),
          },
          { key: "other", label: "Other" },
        ]}
      />,
    );
    const trigger = screen.getByRole("button", { name: "Optionen öffnen" });
    fireEvent.click(trigger);
    fireEvent.click(screen.getByRole("menuitem", { name: "Archivieren" }));
    expect(screen.getByRole("button", { name: /Archivieren läuft/ })).toBeTruthy();
    fireEvent.click(trigger);
    expect(screen.getByRole("button", { name: /Archivieren läuft/ })).toBeTruthy();
    expect(screen.getByText("Stage title")).toBeTruthy();
  });

  it("M6: controlled open=false resets the uncontrolled stage; reopen lands on the list", () => {
    function Harness() {
      const [open, setOpen] = useState(false);
      return (
        <>
          <button type="button" onClick={() => setOpen(false)}>
            parent-close
          </button>
          <Menu
            label="Buch-Optionen"
            triggerLabel="Optionen öffnen"
            triggerContent={<span>du</span>}
            open={open}
            onOpenChange={setOpen}
            items={[
              { key: "archive", label: "Archivieren", confirm: confirmSpec() },
              { key: "other", label: "Other" },
            ]}
          />
        </>
      );
    }
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "Optionen öffnen" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Archivieren" }));
    expect(screen.getByText("Stage title")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "parent-close" }));
    expect(screen.queryByRole("menu")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Optionen öffnen" }));
    expect(screen.queryByText("Stage title")).toBeNull();
    const archiveRow = screen.getByRole("menuitem", { name: "Archivieren" });
    expect(document.activeElement).toBe(archiveRow);
  });

  it("M1: focus-loss body branch — blurred-to-body row becoming disabled moves focus to the trigger", () => {
    const page = (alphaDisabled: boolean) => (
      <Menu
        label="Aktionen"
        triggerLabel="Aktionen öffnen"
        triggerContent={<span>du</span>}
        items={[
          { key: "a", label: "Alpha", disabled: alphaDisabled },
          { key: "b", label: "Beta" },
        ]}
      />
    );
    const { rerender } = render(page(false));
    fireEvent.click(screen.getByRole("button", { name: "Aktionen öffnen" }));
    const trigger = screen.getByRole("button", { name: "Aktionen öffnen" });
    const alpha = screen.getByRole("menuitem", { name: "Alpha" }) as HTMLElement;
    expect(document.activeElement).toBe(alpha);
    alpha.blur();
    expect(document.activeElement).toBe(document.body);
    rerender(page(true));
    expect(document.activeElement).toBe(trigger);
  });

  it("M2a: itemClassName fn result is the whole string on disabled and busy rows too", () => {
    render(
      <Menu
        label="Aktionen"
        triggerLabel="Aktionen öffnen"
        triggerContent={<span>du</span>}
        open
        itemClassName={(s) => `row-${s.key}`}
        items={[
          { key: "a", label: "Alpha", busy: true },
          { key: "b", label: "Beta", disabled: true },
          { key: "c", label: "Gamma" },
        ]}
      />,
    );
    expect(screen.getByRole("menuitem", { name: "Alpha" }).className).toBe("row-a");
    expect(screen.getByRole("menuitem", { name: "Beta" }).className).toBe("row-b");
    expect(screen.getByRole("menuitem", { name: "Gamma" }).className).toBe("row-c");
  });

  it("M2b: panelClassName wins wholesale over legacy className append and align positioning", () => {
    render(
      <Menu
        label="Aktionen"
        triggerLabel="Aktionen öffnen"
        triggerContent={<span>du</span>}
        open
        align="end"
        className="legacy-x"
        panelClassName="panel-x"
        items={[{ key: "a", label: "Alpha" }]}
      />,
    );
    expect(screen.getByRole("menu", { name: "Aktionen" }).className).toBe("panel-x");
  });

  it("N3: plain-string door slots render as-is while busy (no busy tail appended)", () => {
    render(
      <Menu
        label="Buch-Optionen"
        triggerLabel="Optionen öffnen"
        triggerContent={<span>du</span>}
        cancelClassName="cancel-str"
        confirmClassName="confirm-str"
        items={[
          {
            key: "archive",
            label: "Archivieren",
            confirm: confirmSpec({ busy: true, busyLabel: "Archivieren läuft …" }),
          },
          { key: "other", label: "Other" },
        ]}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Optionen öffnen" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Archivieren" }));
    const confirmDoor = screen.getByRole("button", { name: /Archivieren läuft/ }) as HTMLButtonElement;
    const cancelDoor = screen.getByRole("button", { name: "Abbrechen" }) as HTMLButtonElement;
    expect(confirmDoor.disabled).toBe(true);
    expect(cancelDoor.disabled).toBe(true);
    expect(confirmDoor.className).toBe("confirm-str");
    expect(cancelDoor.className).toBe("cancel-str");
  });

  it("M3: portal scroll re-measures and repositions the panel", () => {
    const restoreViewport = stubViewport(1000, 600);
    try {
      let trigRect = { left: 10, right: 110, top: 100, bottom: 140, width: 100, height: 40 };
      render(
        <Menu
          portal
          label="Optionen"
          triggerLabel="Optionen öffnen"
          triggerId="trig"
          triggerContent={<span>du</span>}
          items={[{ key: "a", label: "Alpha" }]}
        />,
      );
      const trigger = screen.getByRole("button", { name: "Optionen öffnen" });
      vi.spyOn(trigger, "getBoundingClientRect").mockImplementation(() => rectOf(trigRect));
      vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue(
        rectOf({ left: 0, right: 150, top: 0, bottom: 120, width: 150, height: 120 }),
      );
      fireEvent.click(trigger);
      let panel = screen.getByRole("menu", { name: "Optionen" }) as HTMLElement;
      expect(panel.style.top).toBe("144px");
      trigRect = { left: 100, right: 300, top: 500, bottom: 540, width: 200, height: 40 };
      fireEvent.scroll(window);
      panel = screen.getByRole("menu", { name: "Optionen" }) as HTMLElement;
      expect(panel.style.left).toBe("100px");
      expect(panel.style.top).toBe("376px");
    } finally {
      restoreViewport();
      vi.restoreAllMocks();
    }
  });

  it("M4: portal below clamps horizontally at the right viewport edge (align start)", () => {
    const restoreViewport = stubViewport(1000, 600);
    try {
      render(
        <Menu
          portal
          label="Optionen"
          triggerLabel="Optionen öffnen"
          triggerId="trig"
          triggerContent={<span>du</span>}
          items={[{ key: "a", label: "Alpha" }]}
        />,
      );
      const trigger = screen.getByRole("button", { name: "Optionen öffnen" });
      vi.spyOn(trigger, "getBoundingClientRect").mockReturnValue(
        rectOf({ left: 900, right: 980, top: 100, bottom: 140, width: 80, height: 40 }),
      );
      vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue(
        rectOf({ left: 0, right: 150, top: 0, bottom: 120, width: 150, height: 120 }),
      );
      fireEvent.click(trigger);
      const panel = screen.getByRole("menu", { name: "Optionen" }) as HTMLElement;
      // Raw left 900 clamped to 1000 - 8 - 150 = 842.
      expect(panel.style.left).toBe("842px");
      expect(panel.style.top).toBe("144px");
    } finally {
      restoreViewport();
      vi.restoreAllMocks();
    }
  });
});
