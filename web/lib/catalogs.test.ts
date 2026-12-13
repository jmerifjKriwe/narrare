import { describe, expect, it } from "vitest";

import type { Catalog } from "./generated/catalogs";
import { catalogText, en } from "./test/catalogs";

/**
 * The single guard site for catalog access in tests: a present key returns
 * its entry, and a missing key or a missing catalog fails immediately,
 * naming the requested key instead of surfacing later as an assertion on
 * `undefined`.
 */
describe("catalogText", () => {
  const catalog: Catalog | undefined = en;

  it("returns the entry for a present key", () => {
    expect(catalogText(catalog, "locale.name")).toBe(catalog?.["locale.name"]);
  });

  it("throws naming the key when the key is absent", () => {
    expect(() => catalogText(catalog, "absent.key" as keyof Catalog)).toThrow("absent.key");
  });

  it("throws naming the requested key when the catalog is undefined", () => {
    expect(() => catalogText(undefined, "absent.key" as keyof Catalog)).toThrow("absent.key");
  });
});
