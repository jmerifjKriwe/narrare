import { availableParallelism } from "node:os";
import { fileURLToPath } from "node:url";

import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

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

// One origin in the browser, as before: /api is forwarded to the FastAPI
// process. In production FastAPI serves the built files itself, so this proxy
// exists only while developing.
export default defineConfig({
  // Per-port cache dir: two Vite instances on different worktrees (different
  // ports) must not share one optimise-deps cache, or they corrupt it.
  cacheDir: `node_modules/.vite-${webPort}`,
  plugins: [react()],
  // Component tests live beside the components they drive, in the capability
  // folders outside web/; the default include (this directory only) would
  // never collect them. The jsdom environment stays a per-file decision —
  // the docblock in each test file — so lib tests keep node semantics.
  test: {
    // One isolated worker per file, but only a share of the machine at once:
    // CI caps at two (T5); a local run claims half the available parallelism
    // so the runner's main process and foreign work keep the other half
    // (#1072). NARRE_WEB_TEST_WORKERS lowers the cap. See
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
    proxy: { "/api": `http://127.0.0.1:${apiPort}` },
    // No-store while the E2E stack runs: the browser must never revalidate the
    // dev graph (see the flag's comment above).
    ...(e2eNoHttpCache ? { headers: { "Cache-Control": "no-store" } } : {}),
  },
});
