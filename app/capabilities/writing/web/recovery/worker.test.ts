import { readFileSync } from "node:fs";
import { describe, expect, it, vi } from "vitest";

// The recovery worker is the delivery contract in its own bytes: it embeds
// the whole reader document, answers nothing but a navigation to the fixed
// scope, and never touches Cache Storage — no generations, no API paths,
// no application shell. The bundle injects the document at build time, so
// the guard pins the generated shape through the source markers. The
// second half of the file loads the script with the build's own injection
// and drives its handlers: what it answers, and what passes through.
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

/** The fixed rescue address, as the registration holds it. */
const SCOPE = "https://app.example/recovery/";

/** The document as the build would inject it — one self-contained page
 *  ending in the terminator the worker checks. */
const DOCUMENT = "<!doctype html><html><body><h1>Entwürfe retten</h1></body></html>\n";

/**
 * Load the worker's source the way the build loads it: the empty document
 * marker replaced with the injected document (the same replace
 * recoveryBundle performs), then the script evaluated against a `self`
 * double that records the listeners instead of registering with a browser.
 * The handlers stay the script's own bytes.
 */
function loadWorker(document: string) {
  const listeners = new Map<string, Array<(event: unknown) => void>>();
  const skipWaiting = vi.fn(async () => undefined);
  const claim = vi.fn(async () => []);
  const self = {
    registration: { scope: SCOPE },
    skipWaiting,
    clients: { claim },
    addEventListener: (type: string, handler: (event: unknown) => void) => {
      listeners.set(type, [...(listeners.get(type) ?? []), handler]);
    },
  };
  const source = readFileSync(new URL("./worker.js", import.meta.url), "utf8")
    .replace('/* document */ ""', () => JSON.stringify(document));
  // The worker is an IIFE-style script, not a module: one call runs it.
  new Function("self", source)(self);
  const handlerFor = (type: string) => {
    const handler = listeners.get(type)?.[0];
    if (!handler) throw new Error("the worker registered no " + type + " handler");
    return handler;
  };
  return { handlerFor, skipWaiting, claim };
}

/** A request double with the three fields the fetch handler reads — the
 *  handler's whole contract is duck-typed on method, mode and url. */
function stubRequest(overrides: Partial<{ method: string; mode: string; url: string }> = {}) {
  return { method: "GET", mode: "navigate", url: SCOPE, ...overrides };
}

function stubEvent(request: unknown) {
  return { request, respondWith: vi.fn() };
}

describe("the fetch handler's answers", () => {
  it("activates immediately on install and claims the clients", async () => {
    const worker = loadWorker(DOCUMENT);
    worker.handlerFor("install")({});
    expect(worker.skipWaiting).toHaveBeenCalledTimes(1);
    const waitUntil = vi.fn();
    worker.handlerFor("activate")({ waitUntil });
    // The claimed promise is the one handed to waitUntil — the browser
    // waits for it before the worker takes over the page.
    expect(waitUntil).toHaveBeenCalledTimes(1);
    await waitUntil.mock.calls[0]![0];
    expect(worker.claim).toHaveBeenCalledTimes(1);
  });

  it("answers a navigation to the exact scope with the embedded document, no-store", async () => {
    const worker = loadWorker(DOCUMENT);
    const event = stubEvent(stubRequest());
    worker.handlerFor("fetch")(event);
    expect(event.respondWith).toHaveBeenCalledTimes(1);
    const response = event.respondWith.mock.calls[0]![0] as Response;
    expect(response.headers.get("content-type")).toBe("text/html; charset=utf-8");
    expect(response.headers.get("cache-control")).toBe("no-store");
    expect(await response.text()).toBe(DOCUMENT);
  });

  it("never answers a POST, subresource or a foreign URL — they fail offline, honestly", () => {
    const worker = loadWorker(DOCUMENT);
    for (const request of [
      stubRequest({ method: "POST" }),
      stubRequest({ mode: "cors" }),
      stubRequest({ url: "https://app.example/recovery/other.html" }),
      stubRequest({ url: "https://app.example/api/writing/novels" }),
    ]) {
      const event = stubEvent(request);
      worker.handlerFor("fetch")(event);
      expect(event.respondWith, JSON.stringify(request)).not.toHaveBeenCalled();
    }
  });

  it("refuses to activate on an incomplete generation — the guard is the load, not the marker", () => {
    expect(() => loadWorker("<!doctype html><html><body>cut off</body></html>")).toThrow(
      "Incomplete recovery document",
    );
  });
});
