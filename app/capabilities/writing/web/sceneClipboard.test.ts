import { describe, expect, it } from "vitest";

import { inspectClipboard, textFromHtml } from "./sceneClipboard";

describe("inspectClipboard", () => {
  it("parses plain Markdown so a pasted mark becomes a real mark", () => {
    const result = inspectClipboard({ text: "**fett** und *weich*", html: "", files: [] });
    expect(result.insert).toBe("**fett** und *weich*");
    expect(result.constructs).toEqual([]);
    expect(result.handled).toBe(true);
  });

  it("degrades a pasted heading and reports it", () => {
    const result = inspectClipboard({ text: "# Kapitel\n\nText.", html: "", files: [] });
    expect(result.insert).toBe("Kapitel\n\nText.");
    expect(result.constructs).toEqual(["heading"]);
  });

  it("keeps a pasted list and degrades inline code and link", () => {
    const result = inspectClipboard({
      text: "- eins\n- zwei\n\n`code`\n\n[Site](https://example.com)",
      html: "",
      files: [],
    });
    expect(result.constructs).toEqual(["code", "link"]);
    expect(result.insert).toBe("- eins\n- zwei\n\ncode\n\nSite");
  });

  it("keeps a plain-text bullet and ordered list as canonical list text", () => {
    const bullet = inspectClipboard({ text: "- eins\n- zwei", html: "", files: [] });
    expect(bullet.constructs).toEqual([]);
    expect(bullet.insert).toBe("- eins\n- zwei");
    expect(bullet.handled).toBe(true);

    const ordered = inspectClipboard({ text: "1. eins\n2. zwei", html: "", files: [] });
    expect(ordered.constructs).toEqual([]);
    expect(ordered.insert).toBe("1. eins\n2. zwei");
    expect(ordered.handled).toBe(true);
  });

  it("leaves a rich HTML list to ProseMirror's slice", () => {
    const result = inspectClipboard({
      text: "eins zwei",
      html: "<ul><li>eins</li><li>zwei</li></ul>",
      files: [],
    });
    expect(result.constructs).toEqual([]);
    expect(result.insert).toBeNull();
    expect(result.handled).toBe(false);
  });

  it("reads unsupported constructs from rich HTML that plain text hides", () => {
    const result = inspectClipboard({
      text: "Titel",
      html: "<h1>Titel</h1><table><tr><td>x</td></tr></table>",
      files: [],
    });
    expect(result.constructs).toEqual(["heading", "table"]);
    expect(result.insert).toBe("Titel");
  });

  it("keeps ProseMirror's slice for rich HTML the profile supports", () => {
    const result = inspectClipboard({
      text: "fett",
      html: "<p><strong>fett</strong></p>",
      files: [],
    });
    expect(result.handled).toBe(false);
    expect(result.insert).toBeNull();
  });

  it("reports a pasted code block once", () => {
    const result = inspectClipboard({
      text: "x",
      html: "<pre><code>x</code></pre>",
      files: [],
    });
    expect(result.constructs).toEqual(["code_block"]);
  });

  it("blocks an image-only clipboard and reports it", () => {
    const result = inspectClipboard({ text: "", html: '<img src="x.png">', files: ["image/png"] });
    expect(result.constructs).toEqual(["image"]);
    expect(result.blocked).toBe(true);
    expect(result.handled).toBe(true);
  });

  it("separates block boundaries without a DOM", () => {
    expect(textFromHtml("<h1>Titel</h1><p>Text.</p>")).toBe("Titel Text.");
    expect(textFromHtml("<ul><li>eins</li><li>zwei</li></ul>")).toBe("eins zwei");
  });

  it("decodes an entity exactly once, never twice", () => {
    expect(textFromHtml("<p>&amp;lt;</p>")).toBe("&lt;");
    expect(textFromHtml("<p>&amp;amp;</p>")).toBe("&amp;");
    expect(textFromHtml("<p>a &amp; b</p>")).toBe("a & b");
  });

  it("degrades HTML-only content instead of dropping it", () => {
    const result = inspectClipboard({
      text: "",
      html: "<h1>Titel</h1><p>Text.</p>",
      files: [],
    });
    expect(result.blocked).toBe(false);
    expect(result.insert).toBe("Titel Text.");
    expect(result.constructs).toEqual(["heading"]);
  });

  it("blocks an HTML-only image with no words", () => {
    const result = inspectClipboard({
      text: "",
      html: '<img src="x.png">',
      files: [],
    });
    expect(result.blocked).toBe(true);
    expect(result.constructs).toEqual(["image"]);
  });

  it("names a non-image file as a file", () => {
    const result = inspectClipboard({
      text: "",
      html: "",
      files: ["text/markdown"],
    });
    expect(result.blocked).toBe(true);
    expect(result.constructs).toEqual(["file"]);
  });

  it("leaves an empty clipboard alone", () => {
    expect(inspectClipboard({ text: "", html: "", files: [] })).toEqual({
      constructs: [],
      insert: null,
      blocked: false,
      handled: false,
    });
  });
});
