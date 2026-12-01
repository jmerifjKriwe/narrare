// @vitest-environment jsdom
/**
 * The shell's pending face (#1034): the visible line is for the eye, the
 * hidden polite region is the reader's copy — and that region must exist
 * empty before the sentence lands, or a region mounted populated speaks
 * nothing (#900's class). The first two legs pin exactly that: the server-
 * rendered first markup carries an empty region, and the mounted face fills
 * it. ChromeFrame's own test pins the composed wait and the one landmark.
 */
import { cleanup, render, screen } from "@testing-library/react";
import { renderToString } from "react-dom/server";
import { afterEach, expect, it } from "vitest";

import { ShellStatus } from "./ShellStatus";

afterEach(cleanup);

const LABEL = "Die Seite wird geladen …";

it("the first markup holds the region empty — the sentence arrives after mount", () => {
  // renderToString runs no effects: this is the committed first paint a
  // screen reader receives before the mount effect fills the region.
  const markup = renderToString(<ShellStatus label={LABEL} testId="shell-route-loading" />);
  expect(markup).toMatch(/<span role="status"[^>]*><\/span>/);
  // The visible copy is the one aria-hidden paragraph, already in the first
  // paint (one sentence, spoken once by the region) — the spinner's own
  // aria-hidden does not satisfy this line.
  expect(markup).toMatch(/<p aria-hidden="true"[^>]*>Die Seite wird geladen …<\/p>/);
});

it("the mounted face fills the region with the same sentence", () => {
  render(<ShellStatus label={LABEL} testId="shell-route-loading" />);
  const face = screen.getByTestId("shell-route-loading");
  expect(face.textContent).toContain(LABEL);
  expect(screen.getByRole("status").textContent).toBe(LABEL);
  // The visible line stays out of the accessibility tree — one sentence,
  // spoken once by the region.
  expect(face.querySelector("p")?.getAttribute("aria-hidden")).toBe("true");
});
