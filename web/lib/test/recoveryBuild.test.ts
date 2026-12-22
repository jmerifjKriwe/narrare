import { describe, expect, it } from "vitest";

import { devCorsOrigin, recoveryBundle } from "../../vite.config";

import { merged } from "./catalogs";

describe("the recovery document's build", () => {
  it("paints the static fallback from the source catalog — no hardcoded copy", async () => {
    const html = (await recoveryBundle()).get("index.html") ?? "";
    const de = (merged.de ?? {}) as Record<string, string>;
    const title = de["writing.workspace.recovery.readerTitle"] ?? "";
    const intro = de["writing.workspace.recovery.readerIntro"] ?? "";
    expect(title).not.toBe("");
    expect(html).toContain(`<h1 id="reader-heading" class="reader__title">${title}</h1>`);
    expect(html).toContain(`<p id="reader-intro" class="reader__intro">${intro}</p>`);
    expect(html).not.toContain("<!-- title -->");
    expect(html).not.toContain("<!-- intro -->");
  });

  it("inlines every registry locale's recovery slice with identical sorted keys", async () => {
    const html = (await recoveryBundle()).get("index.html") ?? "";
    const marker = "const READER_CATALOGS = ";
    const start = html.indexOf(marker) + marker.length;
    const end = html.indexOf(";\nconst READER_SOURCE");
    const table = JSON.parse(html.slice(start, end)) as Record<string, Record<string, string>>;
    const keys = Object.keys(table.de ?? {}).sort();
    expect(keys.length).toBeGreaterThan(0);
    for (const code of Object.keys(table)) {
      expect(Object.keys(table[code] ?? {}).sort(), code).toEqual(keys);
    }
    // The editor's export file name is part of the catalogs, every language.
    expect(keys).toContain("exportFilename");
    expect(table.de?.exportFilename).toBe("szene");
    expect(table.en?.exportFilename).toBe("scene");
  });
});

describe("the dev server's CORS origin", () => {
  it("an ordinary `just dev` refuses the opaque origin", () => {
    const origin = devCorsOrigin(false);
    expect(origin.test("http://localhost:3100")).toBe(true);
    expect(origin.test("http://127.0.0.1:3100")).toBe(true);
    expect(origin.test("http://[::1]:3100")).toBe(true);
    // An opaque origin must never read the dev-served source or the
    // proxied /api GET answers from a plain developer run.
    expect(origin.test("null")).toBe(false);
    expect(origin.test("https://evil.example")).toBe(false);
  });

  it("the E2E stack's flag admits exactly the opaque origin", () => {
    const origin = devCorsOrigin(true);
    expect(origin.test("null")).toBe(true);
    expect(origin.test("http://localhost:3100")).toBe(true);
    expect(origin.test("https://evil.example")).toBe(false);
  });

  it("the shipped config reads the flag — unset means loopback only", async () => {
    delete process.env.NARRE_E2E_NULL_ORIGIN;
    const { default: config } = await import("../../vite.config");
    const origin = (config.server as { cors: { origin: RegExp } }).cors.origin;
    expect(origin.test("null")).toBe(false);
    expect(origin.test("http://127.0.0.1:3100")).toBe(true);
  });
});
