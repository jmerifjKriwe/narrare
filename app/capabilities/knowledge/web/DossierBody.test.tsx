// @vitest-environment jsdom
/**
 * The dossier body renders `entity-dossier/1` as semantic nodes: headings
 * shifted into the page outline, real lists, emphasis, strong, blockquote and
 * a decorative divider, links only from safe schemes. The excerpt, snippet
 * and plain projection carry no authoring markers.
 */
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import {
  DossierBody,
  dossierExcerpt,
  dossierPlainText,
  dossierSnippet,
} from "./DossierBody";

afterEach(cleanup);

describe("DossierBody", () => {
  it("shifts content headings into the dossier outline", () => {
    render(<DossierBody name="Other" content={"# Grant\n\n## Background\n\nText."} />);
    expect(screen.getByRole("heading", { level: 3 }).textContent).toBe("Grant");
    expect(screen.getByRole("heading", { level: 4 }).textContent).toBe("Background");
  });

  it("drops a leading H1 equal to the entity name", () => {
    render(<DossierBody name="Maya Chen" content={"# Maya Chen\n\n## Background\n\nText."} />);
    expect(screen.queryByText("Maya Chen")).toBeNull();
    expect(screen.getByRole("heading", { level: 3 }).textContent).toBe("Background");
  });

  it("renders nested lists as real lists with the ordered start", () => {
    const { container } = render(
      <DossierBody name="X" content={"- one\n  - nested\n\n3. three\n4. four"} />,
    );
    expect(container.querySelectorAll("ul")).toHaveLength(2);
    const ordered = container.querySelector("ol");
    expect(ordered?.getAttribute("start")).toBe("3");
    expect(ordered?.querySelectorAll("li")).toHaveLength(2);
  });

  it("renders emphasis, strong, a blockquote and a decorative divider", () => {
    const { container } = render(
      <DossierBody name="X" content={"A *soft* and **strong** line.\n\n> quoted\n\n---"} />,
    );
    expect(container.querySelector("em")?.textContent).toBe("soft");
    expect(container.querySelector("strong")?.textContent).toBe("strong");
    expect(container.querySelector("blockquote")?.textContent).toContain("quoted");
    expect(container.querySelector("hr")?.getAttribute("role")).toBe("presentation");
  });

  it("renders a safe link with a hardened rel", () => {
    render(<DossierBody name="X" content={"[Site](https://example.com)"} />);
    const link = screen.getByRole("link", { name: "Site" });
    expect(link.getAttribute("href")).toBe("https://example.com");
    expect(link.getAttribute("rel")).toBe("noopener noreferrer");
  });

  it("renders an unsafe link as plain text, never an anchor", () => {
    render(<DossierBody name="X" content={"[bad](javascript:alert(1))"} />);
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.getByText("bad")).toBeTruthy();
  });

  it("renders raw HTML as text, never as markup", () => {
    const { container } = render(<DossierBody name="X" content={"<b>bold</b>"} />);
    expect(container.querySelector("b")).toBeNull();
    expect(container.textContent).toContain("<b>bold</b>");
  });
});

describe("the projection helpers", () => {
  it("strip every authoring marker from the excerpt", () => {
    const excerpt = dossierExcerpt("## Title\n\n**Bold** and *soft*.", "X");
    expect(excerpt).toBe("Title Bold and soft.");
    expect(excerpt).not.toMatch(/[#*]/);
  });

  it("take the first projected line as the snippet", () => {
    expect(dossierSnippet("\n\n## Heading\n\nBody.", "X")).toBe("Heading");
  });

  it("decide emptiness from the projection, not the raw bytes", () => {
    expect(dossierPlainText("---", "X").trim()).toBe("");
    // The leading duplicate H1 disappears entirely.
    expect(dossierPlainText("# Maya Chen", "Maya Chen").trim()).toBe("");
    expect(dossierPlainText("Words.", "X").trim()).toBe("Words.");
  });
});
