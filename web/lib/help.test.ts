// @vitest-environment jsdom
/**
 * The generated help registry against the real topic files: a topic's
 * `load()` resolves the markdown body with its YAML frontmatter already
 * stripped — the metadata the generator scanned (topic, title, surfaces,
 * order) must never reach a reader as rendered text. The component tests
 * mock this module; this one does not.
 */
import { describe, expect, it } from "vitest";

import { helpFor, helpGroups } from "./generated/help";

describe("the generated help registry — real topic bodies", () => {
  it("a real topic's load() starts after the closing frontmatter delimiter", async () => {
    const [topic] = helpFor("writing-bookshelf");
    expect(topic?.id).toBe("writing.bookshelf");

    const body = await topic!.load();

    expect(body.startsWith("---")).toBe(false);
    expect(body.trimStart().startsWith("## The Bookshelf")).toBe(true);
    expect(body).not.toMatch(/^topic:/m);
    expect(body).not.toMatch(/^surfaces:/m);
    expect(body).not.toMatch(/^order:/m);
  });

  it("every registered locale body loads frontmatter-free", async () => {
    expect(helpGroups.length).toBeGreaterThan(0);
    for (const group of helpGroups) {
      for (const [locale, entry] of Object.entries(group.locales)) {
        const body = await entry.load();
        expect(body.startsWith("---"), `${group.id} (${locale})`).toBe(false);
        expect(body, `${group.id} (${locale})`).not.toMatch(/^(topic|title|surfaces|order):/m);
      }
    }
  });
});
