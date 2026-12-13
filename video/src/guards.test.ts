import {describe, expect, it} from "vitest";

import {requireDefined} from "./guards";

describe("requireDefined", () => {
  it("returns a defined value as-is", () => {
    const value = {title: "Answers become canon."};
    expect(requireDefined(value, "Missing value")).toBe(value);
    expect(requireDefined("copy", "Missing value")).toBe("copy");
  });

  it("returns falsy-but-defined values instead of throwing", () => {
    expect(requireDefined(0, "Missing value")).toBe(0);
    expect(requireDefined("", "Missing value")).toBe("");
    expect(requireDefined(false, "Missing value")).toBe(false);
  });

  it("throws an Error with the exact message for undefined", () => {
    expect(() => requireDefined(undefined, "Missing chapter at index 3")).toThrowError(
      new Error("Missing chapter at index 3"),
    );
    expect(() => requireDefined(undefined, "Missing intro copy: en")).toThrow("Missing intro copy: en");
  });
});
