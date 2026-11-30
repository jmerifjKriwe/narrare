import {describe, expect, it} from "vitest";

import {INTRO_COPY_LINES, introCopy, outroCopy, resolvedOutro} from "./copy";

describe("introCopy", () => {
  it("names Narrare and its difference in every locale", () => {
    expect(introCopy("en")).toBe("Narrare · Local-first, AI-assisted writing");
    expect(introCopy("de")).toBe("Narrare · Lokales, KI-gestütztes Schreiben");
    expect(introCopy("fr")).toBe("Narrare · Écriture locale assistée par IA");
    expect(introCopy("unknown")).toBe("Narrare · Local-first, AI-assisted writing");
    for (const line of Object.values(INTRO_COPY_LINES)) {
      expect(line.length).toBeLessThanOrEqual(45);
    }
  });
});

describe("outroCopy", () => {
  it("uses the recipe locale for the closing disclosure", () => {
    expect(outroCopy("en").title).toBe("Answers become canon.");
    expect(outroCopy("fr").title).toBe("Les réponses deviennent canon.");
    expect(outroCopy("de").title).toBe("Aus Antworten wird Kanon.");
  });

  it("keeps every default claim within the card limit", () => {
    for (const locale of ["en", "de", "fr"]) {
      expect(outroCopy(locale).title.length).toBeLessThanOrEqual(30);
    }
  });

  it("falls back to English for an unknown locale", () => {
    expect(outroCopy("unknown")).toEqual(outroCopy("en"));
  });

  it("lets a recipe override the title without losing the localized eyebrow and footer", () => {
    expect(resolvedOutro("en", {title: "You keep the final say."})).toEqual({
      ...outroCopy("en"),
      title: "You keep the final say.",
    });
  });
});
