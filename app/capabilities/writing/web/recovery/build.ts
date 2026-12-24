// The recovery document's composition — writing's own build module. The
// shell's generated table (web/lib/generated/recovery.ts) re-exports it;
// delivery — the dev middleware and the release bundle — stays the shell's
// concern (the server half of it lives in app/api/static_delivery.py). This
// module owns what is delivered: the reader's one build, the writing
// catalogs' recovery slice for every locale, the static fallback paint —
// no hardcoded copy, no delivery code.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { build } from "vite";

// The build's input tree, rooted at writing's web directory: the reader's
// sources in recovery/ and the catalogs beside it. The shell watches this
// directory to invalidate a stale dev bundle, and it serves the bundle at
// the row's mount; a committed generated file cannot carry absolute paths,
// so the shell reads the row's own value.
export const entry = fileURLToPath(new URL("..", import.meta.url));

const recoveryDir = join(entry, "recovery");
const recoveryPrefix = "writing.workspace.recovery.";

/** One locale's writing catalog, read from writing's own i18n directory. */
function readCatalog(code: string): Record<string, string> {
  return JSON.parse(
    readFileSync(join(entry, "i18n/" + code + ".json"), "utf8"),
  ) as Record<string, string>;
}

/** The recovery slice of one catalog: its recovery keys, with the prefix
 *  stripped. */
function recoverySlice(catalog: Record<string, string>, code: string): Record<string, string> {
  const slice: Record<string, string> = {};
  // Code-unit order, never a locale: every machine builds the same bytes.
  for (const key of Object.keys(catalog).sort((a, b) => (a < b ? -1 : a > b ? 1 : 0))) {
    if (key.startsWith(recoveryPrefix)) slice[key.slice(recoveryPrefix.length)] = catalog[key] as string;
  }
  if (!Object.keys(slice).length) throw new Error("No recovery keys in the " + code + " catalog");
  return slice;
}

/** One table per injected locale, key-identical across languages: a slice
 *  that drifts from the first locale's keys is refused, named by locale. */
function recoveryTables(ordered: readonly string[]): Record<string, Record<string, string>> {
  const tables: Record<string, Record<string, string>> = {};
  let keys: string[] | null = null;
  for (const code of ordered) {
    const slice = recoverySlice(readCatalog(code), code);
    const names = Object.keys(slice);
    if (keys === null) keys = names;
    else if (names.join("|") !== keys.join("|")) {
      throw new Error("Recovery keys differ between catalogs (" + code + ")");
    }
    tables[code] = slice;
  }
  return tables;
}

/** The fallback paint's copy — the first registry locale's reader title and
 *  intro. The registry's first entry paints the static fallback and backs
 *  every missing translation; that order is what the injected list carries. */
function fallbackCopy(
  tables: Record<string, Record<string, string>>,
  first: string,
): { readerTitle: string; readerIntro: string } {
  const slice = tables[first];
  if (slice?.readerTitle === undefined || slice?.readerIntro === undefined) {
    throw new Error("The " + first + " catalog lacks the reader's static copy");
  }
  return { readerTitle: slice.readerTitle, readerIntro: slice.readerIntro };
}

/** The recovery slice of every injected locale's writing catalog — sorted,
 *  key-identical across languages — plus the static fallback copy. The list
 *  arrives in the registry's display order, the order the composition read
 *  the registry in before the move; its first entry paints the fallback.
 *  Writing owns the slice, the parity check and the copy, and the shell
 *  names no catalog key. */
function recoveryCatalogs(ordered: readonly string[]): {
  locales: Record<string, Record<string, string>>;
  source: string;
  copy: { readerTitle: string; readerIntro: string };
} {
  const [source] = ordered;
  if (!source) throw new Error("The locale list is empty");
  const tables = recoveryTables(ordered);
  return { locales: tables, source, copy: fallbackCopy(tables, source) };
}

/** The recovery document's one build — the built bytes the dev middleware
 *  serves and the release bundles. Exposed through the generated table for
 *  the shell's delivery and for the unit test that pins the built source:
 *  no hardcoded copy, every locale's slice inlined. */
export async function recoveryBundle(locales: readonly string[]): Promise<Map<string, string>> {
  const result = await build({
    configFile: false,
    root: recoveryDir,
    logLevel: "silent",
    build: {
      write: false,
      lib: { entry: join(recoveryDir, "reader.js"), formats: ["iife"], name: "Reader" },
    },
  });
  const output = Array.isArray(result) ? result[0] : result;
  const script = output && "output" in output && output.output.find(item => item.type === "chunk");
  if (!script || script.type !== "chunk") throw new Error("Missing recovery reader");
  const source = (name: string) => readFileSync(join(recoveryDir, name), "utf8");
  const table = recoveryCatalogs(locales);
  const data = "const READER_CATALOGS = " + JSON.stringify(table.locales) + ";\n" +
    "const READER_SOURCE = " + JSON.stringify(table.source) + ";";
  // The static fallback paint is the first registry locale's own text — no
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
