import { availableParallelism } from "node:os";
import { fileURLToPath } from "node:url";

import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vitest/config";

// The explicit extension: Vite's native config loader, the planned default,
// cannot resolve an extensionless local import.
import { locales, recoveryBuilds } from "./lib/generated/recovery.ts";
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

// The capability recovery builds, delivered by the shell. The generated
// table names every capability that owns a build module — the composition,
// what is delivered, stays in the capability; this plugin owns how it is
// delivered. The server half of that delivery lives in
// app/api/static_delivery.py; here the dev middleware serves the same bytes
// the release bundle emits, under each row's mount. No capability path,
// file or catalog key is named here.
type RecoveryRow = {
  capability: string;
  mount: string;
  entry: string;
  build: (locales: readonly string[]) => Promise<Map<string, string>>;
};

// Exported for the unit test that pins both delivery faces: the dev
// middleware and the release bundle serve the capability's own bytes. The
// rows default to the generated table; tests pass counted stand-ins.
export function recoveryDelivery(rows: readonly RecoveryRow[] = recoveryBuilds): Plugin {
  const states = rows.map((row) => ({
    row,
    files: undefined as Map<string, string> | undefined,
    building: undefined as Promise<Map<string, string>> | undefined,
  }));
  // One nested build at a time per row: racing requests share the same
  // single-flight promise, and a rejected build must not poison the cache —
  // the next request builds again instead of awaiting the dead promise.
  function bundleOnce(state: (typeof states)[number]): Promise<Map<string, string>> {
    if (state.files) return Promise.resolve(state.files);
    state.building ??= state.row.build(locales).then(map => {
      state.files = map;
      state.building = undefined;
      return map;
    });
    state.building.catch(() => {
      state.building = undefined;
    });
    return state.building;
  }
  return {
    name: "recovery-delivery",
    async generateBundle() {
      for (const state of states) {
        for (const [name, source] of await bundleOnce(state)) {
          this.emitFile({ type: "asset", fileName: state.row.mount + "/" + name, source });
        }
      }
    },
    configureServer(server) {
      server.watcher.on("change", file => {
        for (const state of states) {
          if (file.startsWith(state.row.entry)) state.files = undefined;
        }
      });
      for (const state of states) {
        // Register the row's input tree with the watcher too: the change
        // listener alone only hears about files already watched.
        server.watcher.add(state.row.entry);
      }
      for (const state of states) {
        const mount = "/" + state.row.mount;
        server.middlewares.use(mount, async (req, res, next) => {
          try {
            // Connect strips the mounted prefix into req.url ("/" for both
            // /<mount> and /<mount>/, "/?keep=1" for /<mount>?keep=1) and
            // keeps the original url aside: the original pathname tells the
            // bare mount from its directory, the query stays preserved.
            const original = req.originalUrl ?? req.url ?? "/";
            const queryAt = original.indexOf("?");
            const pathname = queryAt >= 0 ? original.slice(0, queryAt) : original;
            const query = queryAt >= 0 ? original.slice(queryAt) : "";
            if (pathname === mount) {
              // /<mount> without the slash is a miss of the fixed scope:
              // 308 to it, query preserved.
              res.statusCode = 308;
              res.setHeader("Location", mount + "/" + query);
              res.end();
              return;
            }
            const rest = req.url ?? "/";
            const restQueryAt = rest.indexOf("?");
            const restPath = restQueryAt >= 0 ? rest.slice(0, restQueryAt) : rest;
            const path = restPath === "/" || restPath === "" ? "index.html" : restPath.slice(1);
            const body = (await bundleOnce(state)).get(path);
            res.setHeader("Cache-Control", "no-store");
            if (!body) res.statusCode = 404;
            else res.setHeader("Content-Type", path.endsWith(".js") ? "text/javascript; charset=utf-8" : "text/html; charset=utf-8");
            res.end(body);
          } catch (error) {
            state.files = undefined;
            next(error);
          }
        });
      }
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
  plugins: [recoveryDelivery(), react()],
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
