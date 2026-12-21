import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// The recovery worker is the delivery contract in its own bytes: it embeds
// the whole reader document, answers nothing but a navigation to the fixed
// scope, and never touches Cache Storage — no generations, no API paths,
// no application shell. The bundle injects the document at build time, so
// the guard pins the generated shape through the source markers.
describe("the recovery worker's delivery contract", () => {
  const source = readFileSync(new URL("./worker.js", import.meta.url), "utf8");

  it("caches nothing — no Cache Storage usage anywhere in the script", () => {
    expect(source).not.toMatch(/caches\./);
    expect(source).not.toMatch(/cacheStorage/i);
  });

  it("intercepts nothing but a navigation to the exact scope — no API path, no shell URL", () => {
    const handler = source.slice(source.indexOf('addEventListener("fetch"'));
    expect(handler).toContain('request.method !== "GET"');
    expect(handler).toContain('request.mode !== "navigate"');
    expect(handler).toContain("request.url !== self.registration.scope");
    expect(source).not.toMatch(/api\//);
    expect(source).not.toMatch(/novels|scenes|assets/);
  });

  it("refuses an incomplete generation — the embedded document must end with the terminator", () => {
    expect(source).toContain(
      'if (!reader?.endsWith("</html>\\n")) throw new Error("Incomplete recovery document")',
    );
    expect(source).toContain('const reader = /* document */ ""');
  });
});
