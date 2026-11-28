import { afterEach, expect, it, vi } from "vitest";

/**
 * The script half of the resolution: a registry that carries `zh-Hans` and
 * whose tags name a longer script-and-region form. The harness follows the
 * Global Constraints' rule for the test bed — reset the module registry,
 * then import what is tested dynamically.
 *
 * The registry is per case because the rule depends on which candidates it
 * carries: `zh-TW` matches nothing beside `zh-Hans`, but reads `zh-Hant`
 * beside it. `loadLocale` fabricates the catalogs module for the codes it is
 * given, `en` (the source) first.
 *
 * The cases rely on the likely-subtags data CLDR ships with the engine, so
 * they speak for the project's Node major, 24 — the major `.nvmrc` names, the
 * only one this machine has, and the one CI runs (24.22.3). Another engine's
 * ICU may imply another script.
 */
async function loadLocale(codes: string[]) {
  vi.resetModules();
  vi.doMock("./generated/catalogs", async (importOriginal) => {
    const real = await importOriginal<typeof import("./generated/catalogs")>();
    const catalogs: Record<string, unknown> = {};
    for (const code of codes) {
      catalogs[code] = code === "en" ? real.catalogs.en : { ...real.catalogs.en, "locale.name": code };
    }
    return {
      ...real,
      locales: codes,
      localeOrder: codes.slice(1).reverse(),
      catalogs,
    };
  });
  return await import("./locale");
}

afterEach(() => {
  vi.doUnmock("./generated/catalogs");
  vi.unstubAllGlobals();
});

it("matches a longer tag onto the same language and script", async () => {
  const { matchLocale, resolveLocale } = await loadLocale(["en", "zh-Hans"]);
  expect(matchLocale("zh-Hans-CN")).toBe("zh-Hans");
  expect(resolveLocale("zh-Hans-CN")).toEqual({ catalog: "zh-Hans", formatLocale: "zh-Hans-CN" });
});

it("matches the exact code", async () => {
  const { matchLocale } = await loadLocale(["en", "zh-Hans"]);
  expect(matchLocale("zh-Hans")).toBe("zh-Hans");
});

it("does not match a script the registry does not carry", async () => {
  const { matchLocale, resolveLocale } = await loadLocale(["en", "zh-Hans"]);
  expect(matchLocale("zh-Hant")).toBeNull();
  expect(resolveLocale("zh-Hant")).toEqual({ catalog: "en", formatLocale: "en" });
});

it("does not serve a Traditional region the Simplified catalog", async () => {
  // `zh-TW`, `zh-HK` and `zh-MO` name no script; CLDR's likely subtags make
  // them `Hant`, and the only candidate is `Hans`. The source answers.
  const { matchLocale, resolveLocale } = await loadLocale(["en", "zh-Hans"]);
  expect(matchLocale("zh-TW")).toBeNull();
  expect(matchLocale("zh-HK")).toBeNull();
  expect(matchLocale("zh-MO")).toBeNull();
  expect(resolveLocale("zh-TW")).toEqual({ catalog: "en", formatLocale: "en" });
});

it("reads a Latin-script region in its language's catalog", async () => {
  // `de-AT` implies `Latn`, and so does `de`: the region is no reason to skip.
  const { matchLocale, resolveLocale } = await loadLocale(["en", "de"]);
  expect(matchLocale("de-AT")).toBe("de");
  expect(resolveLocale("de-AT")).toEqual({ catalog: "de", formatLocale: "de-AT" });
});

it("prefers an unscripted code that implies the tag's script", async () => {
  // `zh` implies `Hans` as `zh-CN` does, and registry order alone would pick
  // either: the unscripted code comes first.
  const { matchLocale, resolveLocale } = await loadLocale(["en", "zh", "zh-Hans"]);
  expect(matchLocale("zh-CN")).toBe("zh");
  expect(resolveLocale("zh-CN")).toEqual({ catalog: "zh", formatLocale: "zh-CN" });
});

it("prefers the unscripted code even when the scripted one is listed first", async () => {
  // The grouping, not the registry order: were a first-compatible matcher in
  // its place, `zh-Hans` would answer here and the rule would change without
  // the suite noticing.
  const { matchLocale } = await loadLocale(["en", "zh-Hans", "zh"]);
  expect(matchLocale("zh-CN")).toBe("zh");
  expect(matchLocale("zh")).toBe("zh");
});

it("reads the Traditional catalog for a Traditional region", async () => {
  const { matchLocale, resolveLocale } = await loadLocale(["en", "zh-Hans", "zh-Hant"]);
  expect(matchLocale("zh-TW")).toBe("zh-Hant");
  expect(matchLocale("zh-HK")).toBe("zh-Hant");
  expect(matchLocale("zh-CN")).toBe("zh-Hans");
  expect(resolveLocale("zh-TW")).toEqual({ catalog: "zh-Hant", formatLocale: "zh-TW" });
});

it("keeps an explicit script with its own catalog when both are carried", async () => {
  const { matchLocale } = await loadLocale(["en", "zh-Hant", "zh-Hans"]);
  expect(matchLocale("zh-Hant")).toBe("zh-Hant");
  expect(matchLocale("zh-Hans")).toBe("zh-Hans");
  expect(matchLocale("zh-Hant-CN")).toBe("zh-Hant");
  expect(matchLocale("zh-Hans-TW")).toBe("zh-Hans");
});

it("resolves the browser's languages through the same rule", async () => {
  // `targetLocale(null)` is the boot's and the switcher's browser path
  // (`fromBrowser`): it must apply what `resolveLocale` pins, not a rule of
  // its own.
  const { targetLocale } = await loadLocale(["en", "zh-Hans"]);
  vi.stubGlobal("navigator", { languages: ["zh-TW"], language: "zh-TW" });
  expect(targetLocale(null)).toBe("en");
  vi.stubGlobal("navigator", { languages: ["zh-TW", "zh-Hans-CN"], language: "zh-TW" });
  expect(targetLocale(null)).toBe("zh-Hans");
});
