// @vitest-environment jsdom
/**
 * The shared Menu (Task 4, D6): the keyboard walk copied from TopBar and
 * IconRail — arrows wrap, Home/End jump, Enter/Space choose, Escape and
 * Tab close back onto the trigger, an outside press just closes.
 */
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Menu } from "./menu";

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
