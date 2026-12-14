import { describe, expect, it } from "vitest";

import { requireDefined } from "./requireDefined";

describe("requireDefined", () => {
  it("returns a defined value, falsy ones included", () => {
    expect(requireDefined("locale", "missing locale")).toBe("locale");
    expect(requireDefined(0, "missing count")).toBe(0);
    expect(requireDefined("", "missing text")).toBe("");
  });

  it("throws the caller's message for undefined", () => {
    expect(() => requireDefined(undefined, "missing locale")).toThrowError(
      new Error("missing locale"),
    );
  });
});
