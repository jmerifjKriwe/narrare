// @vitest-environment jsdom
/**
 * The DOMParser path of `textFromHtml`: a block boundary is a word boundary.
 * The Node fallback is covered in `sceneClipboard.test.ts`; this file proves
 * the path the browser actually takes.
 */
import { describe, expect, it } from "vitest";

import { textFromHtml } from "./sceneClipboard";

describe("textFromHtml in the browser", () => {
  it("separates headings, paragraphs and list items", () => {
    expect(textFromHtml("<h1>Titel</h1><p>Text.</p>")).toBe("Titel Text.");
    expect(textFromHtml("<ul><li>eins</li><li>zwei</li></ul>")).toBe("eins zwei");
    expect(textFromHtml("<blockquote>Zitat</blockquote><p>Danach.</p>")).toBe(
      "Zitat Danach.",
    );
  });

  it("does not double-unescape entities", () => {
    expect(textFromHtml("<p>&amp;lt;</p>")).toBe("&lt;");
  });

  it("keeps inline text joined", () => {
    expect(textFromHtml("<p>a<strong>b</strong>c</p>")).toBe("abc");
  });
});
