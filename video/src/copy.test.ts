import {describe, expect, it} from "vitest";

import {introCopy, outroCopy, resolvedOutro} from "./copy";

describe("introCopy", () => {
  it("localizes the live-demo label and falls back to English", () => {
    expect(introCopy("de")).toBe("Narrare · Live-Produktdemo");
    expect(introCopy("fr")).toBe("Narrare · Démonstration du produit");
    expect(introCopy("en")).toBe("Narrare · Live product demo");
    expect(introCopy("unknown")).toBe("Narrare · Live product demo");
  });
});

describe("outroCopy", () => {
  it("uses the recipe locale for the closing disclosure", () => {
    expect(outroCopy("en").title).toBe("Answers become canon.");
    expect(outroCopy("fr").title).toBe("Les réponses deviennent le canon.");
    expect(outroCopy("de").title).toBe("Aus Antworten wird Kanon.");
  });

  it("falls back to English for an unknown locale", () => {
    expect(outroCopy("unknown")).toEqual(outroCopy("en"));
  });

  it("lets a recipe override the title and body without losing the localized footer", () => {
    expect(
      resolvedOutro("en", {
        title: "You keep the final say.",
        body: "Nothing is saved until you review and approve it.",
      }),
    ).toEqual({
      ...outroCopy("en"),
      title: "You keep the final say.",
      body: "Nothing is saved until you review and approve it.",
    });
  });
});
