import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import { locales } from "../generated/catalogs";
import { ERROR_CODES } from "../generated/errorCodes";
import { catalogText, merged } from "../test/catalogs";
import {
  ApiError,
  CODE_KEY,
  TransportError,
  aiSetupPath,
  codeOf,
  failureKey,
  isNetworkFailure,
} from "./errors";

const WEB = new URL("../..", import.meta.url).pathname;

describe("the one failure shape", () => {
  it("reads the code from each carrier the client builds", () => {
    expect(codeOf(new ApiError("x", { code: "rate-limited" }))).toBe("rate-limited");
    expect(
      codeOf(
        Object.assign(new Error("e"), {
          status: 422,
          detail: { code: "entity-invalid", detail: "…" },
        }),
      ),
    ).toBe("entity-invalid");
    expect(
      codeOf(
        Object.assign(new Error("e"), {
          status: 422,
          body: { detail: { code: "prompt-refused" } },
        }),
      ),
    ).toBe("prompt-refused");
    expect(codeOf(new ApiError("x", { code: "transport" }))).toBeNull();
  });

  it("names a failure by its code first, then its status family", () => {
    expect(failureKey(new ApiError("x", { status: 429, code: "rate-limited" }))).toBe(
      "errors.rateLimited",
    );
    expect(failureKey(new ApiError("x", { code: "budget-refused" }))).toBe(
      "errors.budgetRefused",
    );
    expect(failureKey(new ApiError("x", { status: 404 }))).toBe("errors.notFound");
    expect(failureKey(new ApiError("x", { status: 422 }))).toBe("errors.refused");
    expect(failureKey(new ApiError("x", { status: 503 }))).toBe("errors.server");
  });

  it("names a request that never reached the server", () => {
    expect(failureKey(new TypeError("Failed to fetch"))).toBe("errors.network");
  });

  it("keeps a transport failure recognisable after it is wrapped", () => {
    const transport = new TransportError("x", new TypeError("Failed to fetch"));
    expect(codeOf(transport)).toBeNull();
    expect(isNetworkFailure(transport)).toBe(true);
    expect(failureKey(transport)).toBe("errors.network");
    expect(isNetworkFailure(new ApiError("no job to poll"))).toBe(false);
  });

  it("falls back when nothing names the failure", () => {
    expect(failureKey(new Error("bug"), "writing.shelf.error.title")).toBe(
      "writing.shelf.error.title",
    );
    expect(failureKey(new ApiError("no job to poll"))).toBe("errors.unexpected");
  });

  it("the wire code maps to the notice and the setup path", () => {
    expect(CODE_KEY["ai-disabled"]).toBe("errors.aiDisabled");
    expect(CODE_KEY["llm-not-configured"]).toBe("errors.llmNotConfigured");
    expect(CODE_KEY["embedding-not-configured"]).toBe("errors.embeddingNotConfigured");
    expect(aiSetupPath("ai-disabled")).toBe("/settings/ai-regeln");
    expect(aiSetupPath("llm-not-configured")).toBe("/settings/ai-regeln");
    expect(aiSetupPath("embedding-not-configured")).toBe("/settings/ai-regeln");
    expect(aiSetupPath("provider-unavailable")).toBeNull();
  });

  it("gives every code a sentence in every language", () => {
    for (const code of ERROR_CODES) {
      for (const language of locales) expect(catalogText(merged[language], CODE_KEY[code])).toMatch(/\S/);
    }
  });

  it("lets no request client construct a bare Error", () => {
    // Task 7 replaced `Object.assign(new Error(...), {status})` with the
    // helpers; a scan for `throw new Error(` alone could not see that shape
    // again, nor a bare built-in such as `TypeError`. Any construction of a
    // built-in error type in these two files is a site that owes `refused()` —
    // and calling a built-in Error without `new` still returns one, so the
    // constructor keyword is optional in this scan.
    const bare =
      /\b(?:new\s+)?(?:Error|TypeError|RangeError|ReferenceError|SyntaxError|EvalError|URIError|AggregateError)\s*\(/;
    for (const file of [
      "lib/query.ts",
      "lib/queryCore.ts",
      "lib/settingsQueries.ts",
      "lib/novelQueries.ts",
      "lib/knowledgeQueries.ts",
      "lib/queryInvalidation.ts",
      "lib/assistantQueries.ts",
      "lib/updates.ts",
      "../app/capabilities/writing/web/writingQuery.ts",
      "../app/capabilities/knowledge/web/knowledgeQuery.ts",
      "../app/capabilities/planning/web/planningQuery.ts",
      "../app/capabilities/settings/web/settingsQuery.ts",
    ]) {
      const source = readFileSync(join(WEB, file), "utf8");
      expect(
        source,
        `${file} must not construct a bare Error — request clients use ` +
          "refused() from web/lib/query.ts",
      ).not.toMatch(bare);
    }
  });
});
