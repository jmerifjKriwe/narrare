import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import { locales } from "./generated/catalogs";
import { helpGroups } from "./generated/help";
import { operationById, operations, type OperationId } from "./operations";
import { merged } from "./test/catalogs";

interface OpenApiOperation {
  operationId?: string;
}

interface OpenApiDocument {
  paths: Record<string, Record<string, unknown>>;
}

const OPENAPI = JSON.parse(
  readFileSync(new URL("./api/openapi.json", import.meta.url), "utf8"),
) as OpenApiDocument;

function openApiOperationIds(): string[] {
  const ids: string[] = [];
  for (const item of Object.values(OPENAPI.paths)) {
    for (const operation of Object.values(item)) {
      if (typeof operation !== "object" || operation === null) continue;
      const operationId = (operation as OpenApiOperation).operationId;
      if (typeof operationId === "string") ids.push(operationId);
    }
  }
  return ids;
}

describe("the operation registry helpers", () => {
  it("lists each id once, ordered by owner then name", () => {
    const ids = operations.map((operation) => operation.id);
    expect(new Set(ids).size).toBe(ids.length);

    const ordered = [...operations].sort((a, b) => {
      if (a.owner !== b.owner) return a.owner < b.owner ? -1 : 1;
      return a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
    });
    expect(ids).toEqual(ordered.map((operation) => operation.id));
    for (const operation of operations) {
      expect(operation.id.startsWith(`${operation.owner}.`)).toBe(true);
      expect(operationById(operation.id)).toBe(operation);
    }
  });

  it("resolves every text key in every locale", () => {
    for (const locale of locales) {
      const catalog = merged[locale];
      if (catalog === undefined) throw new Error(`missing catalog: ${locale}`);
      for (const operation of operations) {
        for (const key of [operation.titleKey, operation.purposeKey, operation.limitsKey]) {
          if (key === null) continue;
          expect(catalog[key], `${locale}: ${key}`).toBeTruthy();
        }
      }
    }
  });

  it("maps every binding to one path of the committed OpenAPI document", () => {
    const ids = openApiOperationIds();
    for (const operation of operations) {
      const matches = ids.filter((operationId) => operationId === operation.binding);
      expect(matches, `${operation.id}: ${operation.binding}`).toHaveLength(1);
    }
  });

  it("links only generated help topics", () => {
    const topics = new Set(helpGroups.map((group) => group.id));
    for (const operation of operations) {
      if (operation.help === null) continue;
      expect(topics.has(operation.help), `${operation.id}: ${operation.help}`).toBe(true);
    }
  });

  it("gives absent links null, never an optional property", () => {
    for (const operation of operations) {
      for (const key of ["task", "checkTarget", "help", "limitsKey"] as const) {
        expect(Object.hasOwn(operation, key), `${operation.id}.${key}`).toBe(true);
        expect(operation[key], `${operation.id}.${key}`).not.toBeUndefined();
      }
    }
    const restore = operationById("writing.restore-scene-version");
    expect(restore.task).toBeNull();
    expect(restore.checkTarget).toBeNull();
    expect(restore.limitsKey).toBeNull();
  });

  it("looks up a typed id and throws for any other string", () => {
    expect(operationById("writing.restore-scene-version").id).toBe(
      "writing.restore-scene-version",
    );
    expect(() => operationById("writing.missing" as OperationId)).toThrow("writing.missing");
  });
});
