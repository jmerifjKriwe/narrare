// The notices file is the compliance artifact for the built app: the bundle
// inlines this code, the minifier strips the license comments, so the file is
// the only place the bundled libraries' terms reach the recipient. These
// tests pin the contract `pnpm build` depends on: deterministic rows, the
// full license text for every listed license, and a loud failure when a
// license joins the closure whose text is not embedded.

import { execFileSync } from "node:child_process";

import { describe, expect, it, vi } from "vitest";

import { formatNotices, licensesArgv, readLicenses } from "./generate-notices.mjs";

vi.mock("node:child_process", () => ({ execFileSync: vi.fn() }));

type Entry = {
  name: string;
  versions: string[];
  license?: string;
  author?: string;
  homepage?: string;
};

const pkg = (name: string, versions: string[], extra: Partial<Entry> = {}): Entry => ({
  name,
  versions,
  license: "MIT",
  ...extra,
});

describe("licensesArgv", () => {
  it("scans only the production closure of the web workspace package", () => {
    expect(licensesArgv()).toEqual(["--filter", "web", "licenses", "list", "--prod", "--json"]);
  });
});

describe("readLicenses", () => {
  it("runs the scoped command from the web package and returns its JSON", () => {
    vi.mocked(execFileSync).mockReturnValue('{"MIT": []}');

    expect(readLicenses()).toBe('{"MIT": []}');
    expect(execFileSync).toHaveBeenCalledWith(
      "pnpm",
      licensesArgv(),
      expect.objectContaining({
        cwd: expect.any(String),
        encoding: "utf8",
        stdio: ["ignore", "pipe", "inherit"],
      }),
    );
  });

  it("names the filter when pnpm returns nothing", () => {
    vi.mocked(execFileSync).mockReturnValue("  \n");

    expect(() => readLicenses()).toThrow(/no licenses for --filter web/);
  });
});

describe("formatNotices", () => {
  it("lists each package under its license, groups and rows sorted", () => {
    const notices = formatNotices({
      MIT: [pkg("react", ["19.3.0"]), pkg("@tiptap/core", ["3.31.3"], { author: "ueberdosis" })],
      "BSD-3-Clause": [pkg("intl-messageformat", ["12.1.4"], { homepage: "https://formatjs.io" })],
    });

    // Groups sort by license id, rows inside a group by package name.
    const bsd = notices.indexOf("intl-messageformat");
    const tiptap = notices.indexOf("@tiptap/core");
    const react = notices.indexOf("react");
    expect(bsd).toBeGreaterThan(-1);
    expect(bsd).toBeLessThan(tiptap);
    expect(tiptap).toBeLessThan(react);

    // A row names the package, its version(s) and the metadata attribution.
    expect(notices).toContain("react 19.3.0");
    expect(notices).toContain("@tiptap/core 3.31.3 — ueberdosis");
    expect(notices).toContain("intl-messageformat 12.1.4 (https://formatjs.io)");
  });

  it("embeds the full text of every license it lists", () => {
    const notices = formatNotices({ Unlicense: [pkg("isbot", ["5.2.2"], { license: "Unlicense" })] });

    expect(notices).toContain("This is free and unencumbered software released into the public domain.");
  });

  it("keeps a shared license text holder-neutral — the rows name the holders", () => {
    // The Apache-2.0 group is not one vendor's: @swc/helpers ships beside
    // Adobe's React Aria packages, so a license text carrying one package's
    // applied copyright (Adobe's, as the first embedded text did) attributes
    // the whole group to it. The canonical text keeps the boilerplate's
    // bracketed placeholder; each package's own attribution is its row.
    const notices = formatNotices({
      "Apache-2.0": [pkg("@swc/helpers", ["0.5.23"], { author: "강동윤", license: "Apache-2.0" })],
    });

    expect(notices).toContain("@swc/helpers 0.5.23 — 강동윤");
    expect(notices).toContain("Copyright [yyyy] [name of copyright owner]");
    // No applied copyright — a year and someone's name — may live in any
    // text shared by a whole license group.
    expect(notices).not.toMatch(/Copyright \d{4} /);
  });

  it("fails on a license whose text is not embedded", () => {
    // A notice without its terms would be worse than a red build: a new
    // license in the closure must be added to LICENSE_TEXTS deliberately.
    expect(() => formatNotices({ "GPL-3.0-only": [pkg("surprise", ["1.0.0"])] })).toThrow(
      /no embedded license text/,
    );
  });
});
