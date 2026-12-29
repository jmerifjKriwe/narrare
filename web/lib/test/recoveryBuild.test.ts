import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import type { AddressInfo } from "node:net";
import { describe, expect, it } from "vitest";

import { devCorsOrigin, recoveryDelivery } from "../../vite.config";
import { locales, recoveryBuilds } from "../generated/recovery";

import { merged } from "./catalogs";

// The shell-visible build entry: one row per capability owning a recovery
// build module. The tests below read writing's row and drive both delivery
// faces of the shell's plugin through it.
const row = (() => {
  const found = recoveryBuilds.find((candidate) => candidate.capability === "writing");
  if (!found) throw new Error("No writing row in the generated recovery table");
  return found;
})();

function bundle() {
  return row.build(locales);
}

describe("the recovery document's build", () => {
  it("paints the static fallback from the source catalog — no hardcoded copy", async () => {
    const html = (await bundle()).get("index.html") ?? "";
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
    const html = (await bundle()).get("index.html") ?? "";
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

/** The stand-in for Vite's dev server object: the plugin needs only the
 *  watcher and the middleware hook. Named as the stand-in it is. */
function standInViteServer() {
  type Handler = (req: IncomingMessage, res: ServerResponse, next: (error?: unknown) => void) => void;
  const handlers = new Map<string, Handler>();
  const watchers: Array<(file: string) => void> = [];
  const added: string[] = [];
  return {
    watcher: {
      on: (_event: string, listener: (file: string) => void) => { watchers.push(listener); },
      add: (path: string) => { added.push(path); },
    },
    middlewares: {
      use: (route: string, handler: Handler) => {
        handlers.set(route, handler);
      },
    },
    watchers,
    added,
    handlerFor(route: string) {
      return handlers.get(route);
    },
  };
}

// The plugin, read through only the two faces the delivery owns; both
// stand-ins above and below are named as such.
type Delivery = {
  configureServer?: (server: unknown) => Promise<void> | void;
  generateBundle?: (
    this: { emitFile: (file: { type: "asset"; fileName: string; source: string | Uint8Array }) => void },
  ) => Promise<void> | void;
};

// A counted stand-in row: the plugin's seam lets the test observe when the
// single-flight cache rebuilds and when it serves the built map.
function countedRows() {
  let builds = 0;
  const rows = [
    {
      capability: row.capability,
      mount: row.mount,
      entry: row.entry,
      build: async (locales: readonly string[]) => {
        builds += 1;
        return row.build(locales);
      },
    },
  ];
  return { rows, count: () => builds };
}

function deliveryFaces(rows?: Parameters<typeof recoveryDelivery>[0]): Delivery {
  return recoveryDelivery(rows) as unknown as Delivery;
}

async function withMiddleware(
  run: (base: string, fire: (file: string) => void, added: readonly string[]) => Promise<void>,
  rows?: Parameters<typeof recoveryDelivery>[0],
) {
  const plugin = deliveryFaces(rows);
  const standIn = standInViteServer();
  await plugin.configureServer?.(standIn);
  const handler = standIn.handlerFor("/recovery");
  expect(handler, "no middleware mounted at /recovery").toBeDefined();
  const fire = (file: string) => {
    standIn.watchers.forEach((listener) => {
      listener(file);
    });
  };
  const server = createServer((req, res) => {
    // Stand-in detail: Connect strips the mounted route's prefix from
    // req.url before the handler runs and keeps the original url aside —
    // BOTH "/recovery" and "/recovery/" arrive as req.url "/", a query
    // stays attached to the stripped url, and a subpath keeps the rest
    // after the mount.
    const url = req.url ?? "/";
    (req as IncomingMessage & { originalUrl?: string }).originalUrl = url;
    if (url === "/recovery") req.url = "/";
    else if (url.startsWith("/recovery?") || url.startsWith("/recovery/")) {
      req.url = url.slice("/recovery".length);
    }
    void handler?.(req, res, () => {
      res.statusCode = 500;
      res.end("next called");
    });
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  try {
    await run(`http://127.0.0.1:${(server.address() as AddressInfo).port}`, fire, standIn.added);
  } finally {
    server.closeAllConnections();
    await new Promise<void>((resolve) => server.close(() => resolve()));
  }
}

describe("the dev middleware face", () => {
  it("redirects the bare mount with 308, query preserved", async () => {
    await withMiddleware(async (base) => {
      const bare = await fetch(`${base}/recovery?keep=1`, { redirect: "manual" });
      expect(bare.status).toBe(308);
      expect(bare.headers.get("location")).toBe("/recovery/?keep=1");
    });
  });

  it("serves the bundle's bytes with the delivery headers, then 404s a stranger", async () => {
    await withMiddleware(async (base) => {
      const files = await bundle();
      const page = await fetch(`${base}/recovery/`);
      expect(page.status).toBe(200);
      expect(page.headers.get("cache-control")).toBe("no-store");
      expect(page.headers.get("content-type")).toBe("text/html; charset=utf-8");
      expect(await page.text()).toBe(files.get("index.html"));
      const worker = await fetch(`${base}/recovery/recovery-worker.js`);
      expect(worker.status).toBe(200);
      expect(worker.headers.get("content-type")).toBe("text/javascript; charset=utf-8");
      expect(await worker.text()).toBe(files.get("recovery-worker.js"));
      const absent = await fetch(`${base}/recovery/absent`);
      expect(absent.status).toBe(404);
    });
  });

  it("redirects the exact mount — Connect hands the handler req.url \"/\" and keeps originalUrl", async () => {
    await withMiddleware(async (base) => {
      const bare = await fetch(`${base}/recovery`, { redirect: "manual" });
      expect(bare.status).toBe(308);
      expect(bare.headers.get("location")).toBe("/recovery/");
    });
  });

  it("serves the built document for a query-bearing mount target, never a 404", async () => {
    await withMiddleware(async (base) => {
      const files = await bundle();
      const page = await fetch(`${base}/recovery/?keep=1`);
      expect(page.status).toBe(200);
      expect(page.headers.get("content-type")).toBe("text/html; charset=utf-8");
      expect(await page.text()).toBe(files.get("index.html"));
    });
  });

  it("registers each row's entry directory with the watcher, beyond the change listener", async () => {
    await withMiddleware(async (_base, _fire, added) => {
      expect(added).toEqual([row.entry]);
    });
  });

  it("rebuilds after a change under the row's entry, not after one elsewhere", async () => {
    const counted = countedRows();
    await withMiddleware(
      async (base, fire) => {
        await fetch(`${base}/recovery/`);
        expect(counted.count()).toBe(1);
        fire(`${row.entry}recovery/index.html`);
        await fetch(`${base}/recovery/`);
        expect(counted.count()).toBe(2);
        fire("/somewhere/outside.ts");
        await fetch(`${base}/recovery/`);
        expect(counted.count()).toBe(2);
      },
      counted.rows,
    );
  });
});

describe("the production face", () => {
  it("emits the bundle under the mount", async () => {
    const emitted = new Map<string, string>();
    // Stand-in for Rollup's plugin context: captures what the plugin emits.
    const standInContext = {
      emitFile: (file: { type: "asset"; fileName: string; source: string | Uint8Array }) => {
        emitted.set(file.fileName, String(file.source));
      },
    };
    const plugin = deliveryFaces();
    await plugin.generateBundle?.call(standInContext);
    const files = await bundle();
    expect(emitted.get("recovery/index.html")).toBe(files.get("index.html"));
    expect(emitted.get("recovery/recovery-worker.js")).toBe(files.get("recovery-worker.js"));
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
