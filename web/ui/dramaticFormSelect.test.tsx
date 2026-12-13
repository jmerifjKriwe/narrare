// @vitest-environment jsdom
/**
 * The shared dramatic-form select (#1161): the empty option is always the
 * honest unset, the canonical forms render in the caller's order, and a
 * stored answer outside that vocabulary keeps its own visible option —
 * never silently reading as "no form". The change callback is the one
 * mapping: the empty option means null, every other choice means its id.
 */
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { DramaticFormSelect } from "./dramaticFormSelect";

afterEach(cleanup);

const OPTIONS = [
  { id: "three-act", label: "Drei Akte" },
  { id: "heros-journey", label: "Heldenreise" },
];

function renderSelect(value: string | null, onChange = vi.fn()) {
  render(
    <DramaticFormSelect
      id="form"
      value={value}
      options={OPTIONS}
      noneLabel="— Keine Form —"
      customLabel={(form) => `Eigene Form: ${form}`}
      onChange={onChange}
      inputClassName="input"
    />,
  );
  return { select: screen.getByRole("combobox") as HTMLSelectElement, onChange };
}

describe("DramaticFormSelect", () => {
  it("always offers the empty option first", () => {
    const { select } = renderSelect(null);
    expect(select.options[0]).toMatchObject({ value: "", label: "— Keine Form —" });
  });

  it("renders one option per canonical form, in the caller's order", () => {
    const { select } = renderSelect("three-act");
    expect([...select.options].map((option) => option.value)).toEqual([
      "",
      "three-act",
      "heros-journey",
    ]);
    expect(select.options[1]!.label).toBe("Drei Akte");
  });

  it("keeps a stored value outside the canonical list as its own option", () => {
    const { select } = renderSelect("kishotenketsu");
    expect([...select.options].map((option) => option.value)).toEqual([
      "",
      "three-act",
      "heros-journey",
      "kishotenketsu",
    ]);
    expect(select.options[3]!.label).toBe("Eigene Form: kishotenketsu");
    expect(select.value).toBe("kishotenketsu");
  });

  it("adds no custom option for an empty, null or canonical value", () => {
    for (const value of [null, "", "three-act"]) {
      const { select } = renderSelect(value);
      expect(select.options).toHaveLength(OPTIONS.length + 1);
      cleanup();
    }
  });

  it("maps the empty option to null and every other choice to its id", () => {
    const { select, onChange } = renderSelect("three-act");
    fireEvent.change(select, { target: { value: "heros-journey" } });
    expect(onChange).toHaveBeenLastCalledWith("heros-journey");
    fireEvent.change(select, { target: { value: "" } });
    expect(onChange).toHaveBeenLastCalledWith(null);
  });
});
