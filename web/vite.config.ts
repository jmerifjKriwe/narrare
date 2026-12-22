import { availableParallelism } from "node:os";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vitest/config";
import { build } from "vite";

// The explicit extension: Vite's native config loader, the planned default,
// cannot resolve an extensionless local import.
import { testWorkers } from "./lib/test/workers.ts";

// The shell half of the @shell alias: capabilities under
// app/capabilities/*/web import shell code as @shell/lib/…, and the alias
// must resolve identically here (dev and build) and in typecheck
// (web/tsconfig.json paths). It points one way only — a capability imports
// the shell, never another capability.
const shell = fileURLToPath(new URL(".", import.meta.url));

// The ports are configuration on both sides (#621): app/kernel/testing/stack.py
// forwards its environment to `pnpm dev`, so the E2E stack and this dev server
// share NARRE_E2E_API_PORT / NARRE_E2E_WEB_PORT. Unset means 3100/8000.
const webPort = Number(process.env.NARRE_E2E_WEB_PORT ?? "3100");
const apiPort = Number(process.env.NARRE_E2E_API_PORT ?? "8000");

// Vite answers transformed modules with Cache-Control: no-cache, so a hard
// navigation revalidates the whole unbundled graph with 304s. Chromium loses
// cached module bodies once enough of those accumulate — the writer's-day E2E
// sweep, 24 hard navigations in one context, was exactly that shape — and the
// page never renders (#634). The E2E stack sets this flag so its browser never
// revalidates; `just dev-web` leaves it unset and keeps Vite's fast reloads.
const e2eNoHttpCache = process.env.NARRE_E2E_NO_HTTP_CACHE === "1";

// While the dev server runs, an accepted `Origin: null` is a door a stranger
// can walk through: any website open in the developer's browser could embed
// the dev-served source in a sandboxed frame and read it, and the proxied
// /api GET would answer it the same way. Only the Zen-face E2E proof has a
// legitimate reader behind that marker — its REAL refused store lives in a
// sandboxed iframe whose requests carry `Origin: null` — so the E2E stack
// sets this flag when it spawns the dev server; an ordinary `just dev`
// keeps Vite's localhost-only default.
const e2eNullOrigin = process.env.NARRE_E2E_NULL_ORIGIN === "1";

// Both servers deliver identical standalone bytes. Each worker script owns
// its entire generation, so even a cold start needs no secondary requests.
const recoveryEntry = join(shell, "../app/capabilities/writing/web/recovery");
const recoveryPrefix = "writing.workspace.recovery.";

/** The recovery slice of every registry locale's writing catalog — sorted,
 *  key-identical across languages — plus the source locale's static copy
 *  for the document's fallback paint. */
function recoveryCatalogs(): {
  locales: Record<string, Record<string, string>>;
  source: string;
  copy: { readerTitle: string; readerIntro: string };
} {
  const registry = JSON.parse(
    readFileSync(join(shell, "../i18n/registry/locales.json"), "utf8"),
  ) as { locales: string[] };
  const out: Record<string, Record<string, string>> = {};
  let keys: string[] | null = null;
  let copy: { readerTitle: string; readerIntro: string } | null = null;
  const [source] = registry.locales;
  if (!source) throw new Error("The locale registry is empty");
  for (const code of registry.locales) {
    const catalog = JSON.parse(
      readFileSync(join(shell, "../app/capabilities/writing/web/i18n/" + code + ".json"), "utf8"),
    ) as Record<string, string>;
    const slice: Record<string, string> = {};
    for (const key of Object.keys(catalog).sort()) {
      if (key.startsWith(recoveryPrefix)) slice[key.slice(recoveryPrefix.length)] = catalog[key] as string;
    }
    const names = Object.keys(slice);
    if (!names.length) throw new Error("No recovery keys in the " + code + " catalog");
    if (keys === null) keys = names;
    else if (names.join("|") !== keys.join("|")) {
      throw new Error("Recovery keys differ between catalogs (" + code + ")");
    }
    out[code] = slice;
    if (code === source) {
      if (slice.readerTitle === undefined || slice.readerIntro === undefined) {
        throw new Error("The " + code + " catalog lacks the reader's static copy");
      }
      copy = { readerTitle: slice.readerTitle, readerIntro: slice.readerIntro };
    }
  }
  if (!copy) throw new Error("The registry's source locale holds no recovery slice");
  return { locales: out, source, copy };
}

/** The recovery document's one build — the built bytes the dev middleware
 *  serves and the release bundles. Exported for the unit test that pins the
 *  built source: no hardcoded copy, every locale's slice inlined. */
export async function recoveryBundle(): Promise<Map<string, string>> {
  const entry = recoveryEntry;
  const result = await build({
    configFile: false,
    root: entry,
    logLevel: "silent",
    build: {
      write: false,
      lib: { entry: join(entry, "reader.js"), formats: ["iife"], name: "Reader" },
    },
  });
  const output = Array.isArray(result) ? result[0] : result;
  const script = output && "output" in output && output.output.find(item => item.type === "chunk");
  if (!script || script.type !== "chunk") throw new Error("Missing recovery reader");
  const source = (name: string) => readFileSync(join(entry, name), "utf8");
  const table = recoveryCatalogs();
  const data = "const READER_CATALOGS = " + JSON.stringify(table.locales) + ";\n" +
    "const READER_SOURCE = " + JSON.stringify(table.source) + ";";
  // The static fallback paint is the source catalog's own text — no
  // hardcoded copy in the HTML; the boot re-renders it in the chosen
  // language.
  const html = source("index.html")
    .replace("/* styles */", () => source("reader.css"))
    .replace("<!-- title -->", () => table.copy.readerTitle)
    .replace("<!-- intro -->", () => table.copy.readerIntro)
    .replace("/* catalogs */", () => data.replaceAll("</script", "<\\/script>"))
    .replace("/* reader */", () => script.code.replaceAll("</script", "<\\/script>"));
  const worker = source("worker.js").replace('/* document */ ""', () => JSON.stringify(html));
  return new Map([["index.html", html], ["recovery-worker.js", worker]]);
}

// The reader's copy speaks the catalogs: recoveryBuild inlines the sorted
// writing catalogs' recovery keys for every registry locale, and the
// reader picks the language the editor stored for this profile.
function recoveryBuild(): Plugin {
  const entry = recoveryEntry;
  // One nested build at a time: two /recovery/ requests racing share the
  // same single-flight promise.
  let files: Map<string, string> | undefined;
  let building: Promise<Map<string, string>> | undefined;
  function bundleOnce(): Promise<Map<string, string>> {
    if (files) return Promise.resolve(files);
    building ??= recoveryBundle().then(map => {
      files = map;
      building = undefined;
      return map;
    });
    // A rejected nested build must not poison the cache: the next request
    // builds again instead of awaiting the dead promise forever.
    building.catch(() => {
      building = undefined;
    });
    return building;
  }
  return {
    name: "recovery",
    async generateBundle() {
      for (const [name, source] of await bundleOnce()) {
        this.emitFile({ type: "asset", fileName: "recovery/" + name, source });
      }
    },
    configureServer(server) {
      server.watcher.on("change", file => {
        if (file.startsWith(join(entry, ".."))) files = undefined;
      });
      server.middlewares.use("/recovery", async (req, res, next) => {
        try {
          const rest = req.url ?? "/";
          const queryAt = rest.indexOf("?");
          const query = queryAt >= 0 ? rest.slice(queryAt) : "";
          if (rest === "" || rest.startsWith("?")) {
            // /recovery without the slash is a miss of the fixed scope:
            // 308 to it, query preserved.
            res.statusCode = 308;
            res.setHeader("Location", "/recovery/" + (query === "?" ? "" : query));
            res.end();
            return;
          }
          const path = rest === "/" ? "index.html" : rest.slice(1).split("?")[0] as string;
          const body = (await bundleOnce()).get(path);
          res.setHeader("Cache-Control", "no-store");
          if (!body) res.statusCode = 404;
          else res.setHeader("Content-Type", path.endsWith(".js") ? "text/javascript; charset=utf-8" : "text/html; charset=utf-8");
          res.end(body);
        } catch (error) {
          files = undefined;
          next(error);
        }
      });
    },
  };
}

// One origin in the browser, as before: /api is forwarded to the FastAPI
// process. In production FastAPI serves the built files itself, so this proxy
// exists only while developing.
// The dev server's CORS origin: loopback spellings always, the spec's opaque
// `null` marker only under the flag above. Accepted unconditionally the
// marker is the exposure named there — for as long as `just dev` runs, any
// website could read the dev-served source and the proxied /api GET answers
// from a sandboxed frame. Confined to E2E it stays a test's tool: the
// Zen-face proof's REAL refused store loads the app inside a sandboxed
// iframe — an opaque origin, whose requests carry `Origin: null` — and
// without an ACAO the dev server's module graph never loads there and the
// page stays blank. Production is untouched (FastAPI serves the build) and
// the app's requests carry no credentials.
// Exported for the unit test that pins both faces: an ordinary `just dev`
// must refuse null.
export function devCorsOrigin(acceptNull: boolean): RegExp {
  const loopback = String.raw`https?:\/\/(?:(?:[^:]+\.)?localhost|127\.0\.0\.1|\[::1\])(?::\d+)?`;
  return new RegExp(`^(?:${loopback}${acceptNull ? "|null" : ""})$`);
}

const corsOrigin = devCorsOrigin(e2eNullOrigin);

export default defineConfig({
  // Per-port cache dir: two Vite instances on different worktrees (different
  // ports) must not share one optimise-deps cache, or they corrupt it.
  cacheDir: `node_modules/.vite-${webPort}`,
  plugins: [recoveryBuild(), react()],
  // Component tests live beside the components they drive, in the capability
  // folders outside web/; the default include (this directory only) would
  // never collect them. The jsdom environment stays a per-file decision —
  // the docblock in each test file — so lib tests keep node semantics.
  test: {
    // One isolated worker per file, but only a share of the machine at once:
    // CI caps at two (T5); a local run claims half the machine's available
    // parallelism so the runner's main process and foreign work keep the
    // other half (#1072). NARRE_WEB_TEST_WORKERS lowers the cap. See
    // docs/superpowers/plans/2026-11-22-web-unit-flakes.md.
    maxWorkers: testWorkers(process.env, availableParallelism()),
    unstubGlobals: true,
    restoreMocks: true,
    unstubEnvs: true,
    include: [
      "**/*.{test,spec}.?(c|m)[jt]s?(x)",
      "../app/capabilities/*/web/**/*.{test,spec}.?(c|m)[jt]s?(x)",
    ],
    // The bed every test reads a language's real catalog through: the eager
    // catalogs, the store preloaded with them, and jsdom's missing scrollTo
    // as a no-op. One entry, so no test has to remember any of it.
    setupFiles: ["./lib/test/setup.ts"],
    coverage: {
      provider: "v8",
      reporter: ["text", "lcov"],
      reportsDirectory: "coverage",
      // Capability components live outside this root, in
      // app/capabilities/*/web — the test include above reaches them, but
      // Vitest drops every file outside the root from the report unless
      // coverage.allowExternal is set (default false), so the LCOV report
      // SonarCloud consumes never saw them.
      allowExternal: true,
    },
  },
  resolve: {
    alias: {
      "@shell": shell,
    },
  },
  server: {
    // Bind to IPv4 localhost explicitly: in CI (and on some hosts) `localhost`
    // resolves to ::1 (IPv6) only, so the E2E stack's http://127.0.0.1 web
    // probe would never reach a server bound to `localhost`.
    host: "127.0.0.1",
    // strictPort: a busy chosen port must still fail loudly. Silently moving
    // to +1 would let the E2E suite test a different process than the one it
    // started.
    port: webPort,
    strictPort: true,
    cors: { origin: corsOrigin },
    proxy: { "/api": `http://127.0.0.1:${apiPort}` },
    // No-store while the E2E stack runs: the browser must never revalidate the
    // dev graph (see the flag's comment above).
    ...(e2eNoHttpCache ? { headers: { "Cache-Control": "no-store" } } : {}),
  },
});
