import { readFileSync } from "node:fs";

import { afterEach, describe, expect, it } from "vitest";

import { applyFormality } from "./formality";
import { applyLocale } from "./locale";
import { countWords, formatWordCount } from "./words";

afterEach(() => {
  applyLocale("en");
  applyFormality("informal");
});

/**
 * The client half of the shared word rule (R31): the server is the authority
 * and counts with one whitespace class — `\s` as the database's `[[:space:]]`
 * means it, plus the three near spaces a browser counts, and never U+FEFF,
 * which is a character, not a gap. The probes are the server tests' own four,
 * plus the FEFF line the JS `\s` would get wrong on its own.
 */
describe("countWords", () => {
  it("counts plain words", () => {
    expect(countWords("eins zwei drei")).toBe(3);
  });

  it("splits on the no-break space between words", () => {
    expect(countWords("eins\u00a0zwei")).toBe(2);
  });

  it("counts an ideographic-space-only body as nothing", () => {
    expect(countWords("\u3000")).toBe(0);
  });

  it("counts a figure-space-only body as nothing", () => {
    expect(countWords("\u2007")).toBe(0);
  });

  it("does not split on the zero-width no-break space", () => {
    // JavaScript's own `\s` class contains U+FEFF; the database's does not.
    // The shared rule follows the server: a FEFF joins, it never separates.
    expect(countWords("eins\uFEFFzwei")).toBe(1);
  });

  it("trims both ends, the way the server's one replace does", () => {
    // Without the global flag the one regex stops after its first match:
    // the leading run goes, the trailing one stays, and a padded body
    // counts a word that is not there.
    expect(countWords("  eins zwei  ")).toBe(2);
  });

  it("counts an empty body as nothing", () => {
    expect(countWords("")).toBe(0);
  });

  it("never counts the profile's syntax as words", () => {
    expect(countWords("**eins** *zwei*\n\ndrei\n\n---")).toBe(3);
    expect(countWords("---")).toBe(0);
    expect(countWords("- eins\n- zwei")).toBe(2);
    expect(countWords("1. eins\n2. zwei")).toBe(2);
  });

  it("keeps escaped literal markers as prose", () => {
    // The serializer guards a marker authored as prose with a backslash, so
    // the projection keeps the marker text and it counts as a word.
    expect(countWords("\\- keine Liste")).toBe(3);
    expect(countWords("\\+ keine Liste")).toBe(3);
    expect(countWords("1\\. keine Liste")).toBe(3);
    expect(countWords("\\---")).toBe(1);
    expect(countWords("\\## keine Ueberschrift")).toBe(3);
    // Ten digits are past CommonMark's ordered-marker bound: still prose.
    expect(countWords("1234567890. keine Liste")).toBe(3);
  });

  it("agrees with the shared corpus projection", () => {
    const corpus = JSON.parse(
      readFileSync(new URL("../../app/kernel/content/corpus/corpus.json", import.meta.url), "utf8"),
    ) as { entries: { profile: string; canonical: string; plain: string; name: string }[] };
    for (const entry of corpus.entries.filter((item) => item.profile.startsWith("scene-prose/"))) {
      const expected =
        entry.plain.trim() === "" ? 0 : entry.plain.trim().split(/\s+/).filter(Boolean).length;
      expect(countWords(entry.canonical), entry.name).toBe(expected);
    }
  });
});

describe("formatWordCount", () => {
  it("groups the number the way the locale's formatting does", () => {
    // The count the word-count message prints through the same formatting
    // locale (the rebuilt copy carries its own message); the grouping is
    // the gate here, asserted against the locale directly.
    applyLocale("en");
    applyFormality("informal");

    expect(formatWordCount(1234)).toBe("1,234");
    expect(formatWordCount(1234567)).toBe("1,234,567");
  });
});
