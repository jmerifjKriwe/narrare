// @vitest-environment jsdom
/**
 * The Bone contract (zero-assertions follow-up, Greptile G on PR #1418):
 * Bone carries exactly ONE radius — its default small-control token, or
 * the caller's explicit radius prop. A caller-supplied radius in
 * `className` against Bone's own default would leave two border-radius
 * utilities on one element, and the stylesheet (not class order) picks
 * the winner — the ShelfLoading buttons rendered 4px instead of 8px.
 */
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { Bone } from "./ShelfStates";

afterEach(() => cleanup());

/** The border-radius utilities on one element's class list. */
function radii(className: string): string[] {
  return className.split(/\s+/).filter((token) => token.startsWith("rounded"));
}

describe("Bone", () => {
  it("carries the small-control radius by default, exactly once", () => {
    const { container } = render(<Bone className="h-4 w-4" />);
    const bone = container.querySelector("div");
    expect(bone?.getAttribute("aria-hidden")).toBe("true");
    expect(radii(bone?.className ?? "")).toEqual(["rounded-[var(--radius-sm)]"]);
  });

  it("takes the caller's radius prop instead of its default", () => {
    const { container } = render(<Bone className="h-4 w-4" radius="rounded-full" />);
    const bone = container.querySelector("div");
    expect(radii(bone?.className ?? "")).toEqual(["rounded-full"]);
  });

  it("no Bone call site in this folder carries a radius in className", () => {
    // The regression scan behind the contract above: a radius smuggled
    // in className would silently revive the two-radii-one-element bug
    // at that call site, whatever the prop contract says.
    const dir = decodeURIComponent(new URL(".", import.meta.url).pathname).replace(/^\/@fs/, "");
    const offenders: string[] = [];
    for (const name of readdirSync(dir)) {
      if (!name.endsWith(".tsx") || name.includes(".test.")) continue;
      const source = readFileSync(join(dir, name), "utf8");
      for (const tag of source.matchAll(/<Bone\b[^>]*>/gs)) {
        const cls = /className="([^"]*)"/.exec(tag[0])?.[1] ?? "";
        if (/\brounded/.test(cls)) offenders.push(`${name}: ${cls}`);
      }
    }
    expect(offenders).toEqual([]);
  });

  it("takes a corner-scoped cover radius without the default", () => {
    const { container } = render(
      <Bone className="h-4 w-4" radius="rounded-r-[var(--cover-radius-5)]" />,
    );
    const bone = container.querySelector("div");
    expect(radii(bone?.className ?? "")).toEqual(["rounded-r-[var(--cover-radius-5)]"]);
  });
});