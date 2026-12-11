// @vitest-environment jsdom
/**
 * The shared markdown factory (`markdownComponents`) behind the release
 * notes and help centre dialogs: one map, heading-shifted per dialog.
 * Offset 1 (release notes) lands a raw `<h1>` on the panel's second
 * level and styles ranks 1–3; deeper ranks keep the bare default.
 * Offset 2 (help centre) shifts one more level and clamps at `<h6>`.
 * The link/image rules are the dialogs' shared contract: never fetch
 * on open, never nest anchors, never `href=""`.
 */
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import ReactMarkdown from "react-markdown";

import { markdownComponents } from "./markdownComponents";

const BODY = [
  "# One",
  "",
  "## Two",
  "",
  "### Three",
  "",
  "#### Four",
  "",
  "##### Five",
  "",
  "###### Six",
  "",
  "Para with [a link](https://example.test/page) and `code` and [gone](javascript:alert(1)).",
  "",
  "1. first",
  "2. second",
  "",
  "- bullet",
  "",
  "```",
  "fenced",
  "```",
  "",
  "![Alt text](https://example.test/shot.png)",
  "",
  "[![Badge](https://example.test/badge.svg)](https://example.test/ci)",
  "",
  "![](https://example.test/only-src.png)",
  "",
  "![No source]()",
].join("\n");

function renderBody(offset: 1 | 2) {
  return render(<ReactMarkdown components={markdownComponents(offset)}>{BODY}</ReactMarkdown>);
}

afterEach(() => {
  cleanup();
});

describe("markdownComponents — the heading shift", () => {
  it("offset 1 styles ranks 1–3 one level down and leaves deeper ranks bare", () => {
    const view = renderBody(1);

    expect(screen.getByRole("heading", { name: "One" }).tagName).toBe("H2");
    expect(screen.getByRole("heading", { name: "One" }).className).toContain("text-title");
    expect(screen.getByRole("heading", { name: "Two" }).tagName).toBe("H3");
    expect(screen.getByRole("heading", { name: "Two" }).className).toContain("text-emph");
    expect(screen.getByRole("heading", { name: "Three" }).tagName).toBe("H4");
    expect(screen.getByRole("heading", { name: "Three" }).className).toContain("text-label");
    for (const [name, tag] of [
      ["Four", "H4"],
      ["Five", "H5"],
      ["Six", "H6"],
    ] as const) {
      const heading = screen.getByRole("heading", { name });
      expect(heading.tagName).toBe(tag);
      expect(heading.className).toBe("");
    }
    view.unmount();
  });

  it("offset 2 shifts ranks 1–3 two levels down and clamps the rest at h6", () => {
    const view = renderBody(2);

    expect(screen.getByRole("heading", { name: "One" }).tagName).toBe("H3");
    expect(screen.getByRole("heading", { name: "One" }).className).toContain("text-title");
    expect(screen.getByRole("heading", { name: "Two" }).tagName).toBe("H4");
    expect(screen.getByRole("heading", { name: "Two" }).className).toContain("text-emph");
    expect(screen.getByRole("heading", { name: "Three" }).tagName).toBe("H5");
    expect(screen.getByRole("heading", { name: "Three" }).className).toContain("text-meta");
    for (const name of ["Four", "Five", "Six"]) {
      expect(screen.getByRole("heading", { name }).tagName).toBe("H6");
    }
    expect(screen.getByRole("heading", { name: "Four" }).className).toContain("text-meta");
    expect(screen.getByRole("heading", { name: "Five" }).className).toContain("text-eyebrow");
    expect(screen.getByRole("heading", { name: "Six" }).className).toContain("text-eyebrow");
    view.unmount();
  });
});

describe("markdownComponents — the shared body rules", () => {
  it("renders lists, code and links, drops a sanitized href to text, and never fetches an image", () => {
    const view = renderBody(2);
    const root = view.container;

    expect(root.querySelector("ol")?.tagName).toBe("OL");
    expect(root.querySelector("ul")?.tagName).toBe("UL");
    expect(root.querySelector("pre")?.textContent).toContain("fenced");
    expect(screen.getByText("code").tagName).toBe("CODE");

    const link = screen.getByRole("link", { name: "a link" });
    expect(link.getAttribute("href")).toBe("https://example.test/page");
    expect(link.getAttribute("target")).toBe("_blank");
    expect(link.getAttribute("rel")).toBe("noreferrer");
    // A link whose href sanitized to empty stands as text, no anchor.
    expect(screen.queryByRole("link", { name: "gone" })).toBeNull();
    expect(root.textContent).toContain("gone");
    expect(root.querySelector('a[href=""]')).toBeNull();

    // No auto-fetch: no <img> anywhere; images are links or text.
    expect(root.querySelector("img")).toBeNull();
    const shot = screen.getByRole("link", { name: "Alt text" });
    expect(shot.getAttribute("href")).toBe("https://example.test/shot.png");
    // An image with no alt falls back to its source as the link's label.
    const onlySrc = screen.getByRole("link", { name: "https://example.test/only-src.png" });
    expect(onlySrc.getAttribute("href")).toBe("https://example.test/only-src.png");
    // An image whose source sanitized to empty is text, not an anchor.
    expect(screen.getByText("No source")).toBeTruthy();

    // A linked image's alt is the outer link's text, never a nested anchor.
    expect(root.querySelectorAll("a a")).toHaveLength(0);
    const badge = screen.getByRole("link", { name: "Badge" });
    expect(badge.getAttribute("href")).toBe("https://example.test/ci");
    expect(within(root).getAllByText("Badge")).toHaveLength(1);
    view.unmount();
  });
});
