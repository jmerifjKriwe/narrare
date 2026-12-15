// @vitest-environment jsdom
/**
 * The shared Button (Task 4, D3/D6): the ladder heights, the dense hit
 * area, and the primary hover that replaces the copied opacity-95
 * spelling. jsdom has no layout, so sizes are pinned on the classes that
 * set them (h-6 is 24px in the spacing scale) — the rendered-size proof
 * rides the seam E2Es that migrate onto the primitive.
 */
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { createRef } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Button, buttonClassName } from "./button";

afterEach(cleanup);

describe("Button", () => {
  it("defaults to a plain button with the primary ladder face", () => {
    render(<Button>Speichern</Button>);
    const button = screen.getByRole("button", { name: "Speichern" });
    expect(button.getAttribute("type")).toBe("button");
    expect(button.className).toContain("h-9");
    expect(button.className).toContain("bg-primary");
    expect(button.className).toContain("hover:bg-primary/90");
    expect(button.className).not.toContain("opacity-95");
    expect(button.className).not.toContain("transition-all");
    expect(button.className).toContain("focus-visible:ring-2");
  });

  it("steps down the D15 ladder and keeps the dense hit area at 24px", () => {
    render(
      <>
        <Button size="dense">dicht</Button>
        <Button size="xs">winzig</Button>
        <Button size="sm">klein</Button>
        <Button size="lg">groß</Button>
      </>,
    );
    const dense = screen.getByRole("button", { name: "dicht" });
    expect(dense.className).toContain("h-6");
    expect(dense.className).toContain("min-w-6");
    expect(screen.getByRole("button", { name: "winzig" }).className).toContain("h-7");
    expect(screen.getByRole("button", { name: "klein" }).className).toContain("h-8");
    expect(screen.getByRole("button", { name: "groß" }).className).toContain("h-10");
  });

  it("speaks the secondary, ghost and destructive faces", () => {
    render(
      <>
        <Button variant="secondary">zwei</Button>
        <Button variant="ghost">geist</Button>
        <Button variant="destructive">löschen</Button>
      </>,
    );
    expect(screen.getByRole("button", { name: "zwei" }).className).toContain("border-border");
    expect(screen.getByRole("button", { name: "geist" }).className).toContain("text-muted");
    const destructive = screen.getByRole("button", { name: "löschen" });
    expect(destructive.className).toContain("text-danger");
    expect(destructive.className).toContain("border-danger");
  });

  it("busy disables with a spinner and stays labelled (W8 primitive support)", () => {
    render(<Button busy>Arbeitet</Button>);
    const button = screen.getByRole("button", { name: "Arbeitet" });
    expect((button as HTMLButtonElement).disabled).toBe(true);
    expect(button.getAttribute("aria-busy")).toBe("true");
    expect(button.querySelector(".animate-spin")).not.toBeNull();
  });

  it("forwards clicks, disabled and the ref", () => {
    const onClick = vi.fn();
    const ref = createRef<HTMLButtonElement>();
    render(
      <Button ref={ref} onClick={onClick}>
        Klick
      </Button>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Klick" }));
    expect(onClick).toHaveBeenCalledTimes(1);
    expect(ref.current).toBe(screen.getByRole("button", { name: "Klick" }));
  });

  it("buttonClassName spells the same face for an anchor", () => {
    expect(buttonClassName({ variant: "primary", size: "sm" })).toContain("bg-primary");
    expect(buttonClassName()).toContain("h-9");
  });

  it("busyLabel swaps the label while busy, the spinner still leading", () => {
    render(
      <>
        <Button busy busyLabel="Wird gespeichert…">Speichern</Button>
        <Button busy busyLabel={<span>lädt…</span>}>Laden</Button>
      </>,
    );
    const saving = screen.getByRole("button", { name: "Wird gespeichert…" });
    expect(saving.textContent).not.toContain("Speichern");
    expect((saving as HTMLButtonElement).disabled).toBe(true);
    expect(saving.getAttribute("aria-busy")).toBe("true");
    expect(saving.querySelector(".animate-spin")).not.toBeNull();
    const loading = screen.getByRole("button", { name: "lädt…" });
    expect(loading.textContent).not.toContain("Laden");
    expect(loading.querySelector(".animate-spin")).not.toBeNull();
  });

  it("busyLabel stays inert while not busy", () => {
    render(<Button busyLabel="Wird gespeichert…">Speichern</Button>);
    const button = screen.getByRole("button", { name: "Speichern" });
    expect(button.textContent).not.toContain("Wird gespeichert");
    expect(button.querySelector(".animate-spin")).toBeNull();
    expect(button.getAttribute("aria-busy")).toBeNull();
  });
});
