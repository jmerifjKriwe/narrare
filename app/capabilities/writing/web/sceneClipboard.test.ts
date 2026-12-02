import { describe, expect, it } from "vitest";

import { inspectClipboard } from "./sceneClipboard";

describe("inspectClipboard", () => {
  it("parses plain Markdown so a pasted mark becomes a real mark", () => {
    const result = inspectClipboard({ text: "**fett** und *weich*", html: "", files: 0 });
    expect(result.insert).toBe("**fett** und *weich*");
    expect(result.constructs).toEqual([]);
    expect(result.handled).toBe(true);
  });

  it("degrades a pasted heading and reports it", () => {
    const result = inspectClipboard({ text: "# Kapitel\n\nText.", html: "", files: 0 });
    expect(result.insert).toBe("Kapitel\n\nText.");
    expect(result.constructs).toEqual(["heading"]);
  });

  it("degrades a pasted list, inline code and link", () => {
    const result = inspectClipboard({
      text: "- eins\n- zwei\n\n`code`\n\n[Site](https://example.com)",
      html: "",
      files: 0,
    });
    expect(result.constructs).toEqual(["list", "code", "link"]);
    expect(result.insert).toBe("eins\n\nzwei\n\ncode\n\nSite");
  });

  it("reads unsupported constructs from rich HTML that plain text hides", () => {
    const result = inspectClipboard({
      text: "Titel",
      html: "<h1>Titel</h1><table><tr><td>x</td></tr></table>",
      files: 0,
    });
    expect(result.constructs).toEqual(["heading", "table"]);
    expect(result.insert).toBe("Titel");
  });

  it("keeps ProseMirror's slice for rich HTML the profile supports", () => {
    const result = inspectClipboard({
      text: "fett",
      html: "<p><strong>fett</strong></p>",
      files: 0,
    });
    expect(result.handled).toBe(false);
    expect(result.insert).toBeNull();
  });

  it("reports a pasted code block once", () => {
    const result = inspectClipboard({
      text: "x",
      html: "<pre><code>x</code></pre>",
      files: 0,
    });
    expect(result.constructs).toEqual(["code_block"]);
  });

  it("blocks an image-only clipboard and reports it", () => {
    const result = inspectClipboard({ text: "", html: '<img src="x.png">', files: 1 });
    expect(result.constructs).toEqual(["image"]);
    expect(result.blocked).toBe(true);
    expect(result.handled).toBe(true);
  });

  it("leaves an empty clipboard alone", () => {
    expect(inspectClipboard({ text: "", html: "", files: 0 })).toEqual({
      constructs: [],
      insert: null,
      blocked: false,
      handled: false,
    });
  });
});
