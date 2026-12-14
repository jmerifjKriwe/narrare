// @vitest-environment jsdom
/**
 * The generic Select (Task 4, D6/D8): the dramaticFormSelect precedent
 * generalised — chevron overlay, the honest empty option, and the same
 * describedby wiring the Input enforces.
 */
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Select } from "./select";

afterEach(cleanup);

const OPTIONS = [
  { value: "a", label: "Alpha" },
  { value: "b", label: "Beta" },
];

describe("Select", () => {
  it("renders label, options and the empty option", () => {
    render(<Select id="s" label="Form" noneLabel="Keine" value="" options={OPTIONS} onChange={vi.fn()} />);
    const select = screen.getByLabelText("Form") as HTMLSelectElement;
    expect(select.tagName).toBe("SELECT");
    expect(screen.getByRole("option", { name: "Keine" })).toBeTruthy();
    expect(screen.getByRole("option", { name: "Alpha" })).toBeTruthy();
    expect(select.querySelector("option[value='']")).not.toBeNull();
  });

  it("reports the chosen value as a string", () => {
    const onChange = vi.fn();
    render(<Select id="s2" label="Form" value="a" options={OPTIONS} onChange={onChange} />);
    fireEvent.change(screen.getByLabelText("Form"), { target: { value: "b" } });
    expect(onChange).toHaveBeenCalledWith("b");
  });

  it("wires hint and error describedby like the Input", () => {
    render(
      <Select id="s3" label="Form" hint="Ein Hinweis." error="Wahl fehlt." value="" options={OPTIONS} onChange={vi.fn()} />,
    );
    const select = screen.getByLabelText("Form");
    const described = (select.getAttribute("aria-describedby") ?? "").split(" ");
    expect(described).toContain("s3-hint");
    expect(described).toContain("s3-error");
    expect(select.getAttribute("aria-invalid")).toBe("true");
    expect(select.className).toContain("border-danger");
    expect(select.className).not.toContain("border-border");
  });

  it("draws the chevron and forwards name/disabled", () => {
    render(<Select id="s4" label="Form" name="form" value="a" options={OPTIONS} onChange={vi.fn()} disabled />);
    const select = screen.getByLabelText("Form") as HTMLSelectElement;
    expect(select.name).toBe("form");
    expect(select.disabled).toBe(true);
    expect(select.parentElement?.querySelector("svg")).not.toBeNull();
  });
});
