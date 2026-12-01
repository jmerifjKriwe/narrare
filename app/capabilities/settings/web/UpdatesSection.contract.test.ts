// @vitest-environment node
/**
 * The Updates section's interval mirror, pinned to the API contract.
 *
 * The web states the bounds and the null-reset value itself — a capability
 * never imports the kernel's Python (rule 1). The committed OpenAPI document
 * is the API's own answer, so reading it here turns a backend change into a
 * red web suite instead of a form that silently accepts the old range. The
 * document carries the null-reset value as `x-narrare-null-reset`, so the web
 * default is pinned to the same contract as the bounds.
 */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import {
  UPDATE_INTERVAL_DEFAULT,
  UPDATE_INTERVAL_MAX,
  UPDATE_INTERVAL_MIN,
} from "./updateInterval";

type Bound = { minimum?: number; maximum?: number };

const DOCUMENT = fileURLToPath(
  new URL("../../../../web/lib/api/openapi.json", import.meta.url),
);

const document = JSON.parse(readFileSync(DOCUMENT, "utf8")) as {
  components: {
    schemas: {
      SettingsUpdate: {
        properties: {
          update_check_interval_days: {
            anyOf: Bound[];
            "x-narrare-null-reset": number;
          };
        };
      };
    };
  };
};

const field =
  document.components.schemas.SettingsUpdate.properties.update_check_interval_days;
const integer = field.anyOf.find(
  (entry) => entry.minimum !== undefined && entry.maximum !== undefined,
);

describe("the Updates section's interval mirror", () => {
  it("carries the API's own bounds", () => {
    expect(integer).toBeDefined();
    expect(UPDATE_INTERVAL_MIN).toBe(integer?.minimum);
    expect(UPDATE_INTERVAL_MAX).toBe(integer?.maximum);
  });

  it("carries the null-reset value the API states", () => {
    expect(UPDATE_INTERVAL_DEFAULT).toBe(field["x-narrare-null-reset"]);
  });
});
