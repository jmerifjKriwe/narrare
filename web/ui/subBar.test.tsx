// @vitest-environment jsdom
/**
 * The shared SubBar (Task 4, D6): the six hand-rolled subnav blocks'
 * geometry — a bordered strip on the low surface, the page chip, the
 * left group and the right-hand actions.
 */
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { SubBar } from "./subBar";

afterEach(cleanup);

describe("SubBar", () => {
  it("renders the chip, the left group and the actions on the strip", () => {
    render(
      <SubBar label="Wissen" actions={<button type="button">Neu</button>}>
        <button type="button">Übersicht</button>
      </SubBar>,
    );
    expect(screen.getByText("Wissen")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Übersicht" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Neu" })).toBeTruthy();
    const bar = screen.getByText("Wissen").closest("div");
    expect(bar?.className).toContain("border-b");
    expect(bar?.className).toContain("bg-surface-container-low");
    expect(bar?.className).toContain("shrink-0");
  });

  it("the chip carries an icon node beside its text", () => {
    render(
      <SubBar label={<><span aria-hidden="true">◆</span> Wissen</>}>
        <span>Gruppe</span>
      </SubBar>,
    );
    expect(screen.getByText(/Wissen/)).toBeTruthy();
    expect(screen.getByText("◆")).toBeTruthy();
  });

  it("stands without a label", () => {
    render(
      <SubBar>
        <span>Gruppe</span>
      </SubBar>,
    );
    expect(screen.getByText("Gruppe")).toBeTruthy();
  });
});

describe("SubBar heading label (Task 7, D2)", () => {
  it("renders the page chip as the one visible h1 when heading is set", () => {
    render(
      <SubBar heading label="Wissen">
        <span>Gruppe</span>
      </SubBar>,
    );
    const heading = screen.getByRole("heading", { level: 1, name: "Wissen" });
    expect(heading.tagName).toBe("H1");
    expect(heading.className).toContain("rounded-full");
  });

  it("keeps the chip a plain span by default", () => {
    render(
      <SubBar label="Wissen">
        <span>Gruppe</span>
      </SubBar>,
    );
    expect(screen.queryByRole("heading", { level: 1 })).toBeNull();
  });
});
