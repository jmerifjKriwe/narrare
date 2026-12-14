// @vitest-environment jsdom
/**
 * The shared Input (Task 4, D8): the primitive wires aria-invalid and
 * aria-describedby to BOTH the hint and the error — the GoalSetter
 * hint-only wiring is the defect this standard fixes — and forwards the
 * name/autocomplete pair W4 asks for.
 */
import { cleanup, render, screen } from "@testing-library/react";
import { createRef } from "react";
import { afterEach, describe, expect, it } from "vitest";

import { Input } from "./input";

afterEach(cleanup);

describe("Input", () => {
  it("associates the label by htmlFor/id", () => {
    render(<Input id="field-name" label="Name" />);
    expect(screen.getByLabelText("Name")).toBeTruthy();
    expect(document.getElementById("field-name")).toBeTruthy();
  });

  it("wires describedby to hint and error together, never hint-only", () => {
    render(<Input id="f" label="Name" hint="Der Anzeigename." error="Name fehlt." />);
    const input = screen.getByLabelText("Name");
    const described = (input.getAttribute("aria-describedby") ?? "").split(" ");
    expect(described).toContain("f-hint");
    expect(described).toContain("f-error");
    expect(document.getElementById("f-hint")?.textContent).toBe("Der Anzeigename.");
    expect(document.getElementById("f-error")?.textContent).toBe("Name fehlt.");
    expect(input.getAttribute("aria-invalid")).toBe("true");
    // The error border replaces the resting one — exactly one stands.
    expect(input.className).toContain("border-danger");
    expect(input.className).not.toContain("border-border");
  });

  it("hint alone stays valid: describedby names the hint, no invalid", () => {
    render(<Input id="f2" label="Name" hint="Der Anzeigename." />);
    const input = screen.getByLabelText("Name");
    expect(input.getAttribute("aria-describedby")).toBe("f2-hint");
    expect(input.getAttribute("aria-invalid")).not.toBe("true");
  });

  it("forwards name, autocomplete, type and disabled", () => {
    render(<Input id="f3" label="E-Mail" name="email" autoComplete="email" type="email" disabled />);
    const input = screen.getByLabelText("E-Mail") as HTMLInputElement;
    expect(input.name).toBe("email");
    expect(input.getAttribute("autocomplete")).toBe("email");
    expect(input.type).toBe("email");
    expect(input.disabled).toBe(true);
  });

  it("required reaches the control, not only the asterisk", () => {
    render(<Input id="f5" label="Pflichtfeld" required />);
    const input = screen.getByLabelText(/Pflichtfeld/) as HTMLInputElement;
    expect(input.required).toBe(true);
    expect(document.querySelector("label")?.textContent).toContain("*");
  });

  it("mints an id when the caller renders none", () => {
    render(<Input label="Ohne Id" />);
    const input = screen.getByLabelText("Ohne Id");
    expect(input.id).not.toBe("");
  });

  it("multiline renders a textarea under the same wiring", () => {
    render(<Input id="f4" label="Klappentext" hint="Zwei Sätze." error="Zu lang." multiline rows={3} required />);
    const area = screen.getByLabelText(/Klappentext/) as HTMLTextAreaElement;
    expect(area.tagName).toBe("TEXTAREA");
    expect(area.rows).toBe(3);
    expect(area.getAttribute("aria-describedby")).toContain("f4-error");
    expect(area.getAttribute("aria-invalid")).toBe("true");
    expect(area.required).toBe(true);
  });

  it("forwards the ref so a form can focus its first error", () => {
    const ref = createRef<HTMLInputElement>();
    render(<Input ref={ref} label="Ref-Feld" />);
    expect(ref.current).toBe(screen.getByLabelText("Ref-Feld"));
  });
});
