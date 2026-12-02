import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import { canonicalize, projectText } from "./index";
import type { Normalization, ProfileId } from "./ast";

type Entry = {
  name: string;
  profile: ProfileId;
  name_field?: string;
  source: string;
  canonical: string;
  plain: string;
  normalizations: Normalization[];
};

const corpus = JSON.parse(
  readFileSync(new URL("../../../app/kernel/content/corpus/corpus.json", import.meta.url), "utf8"),
) as { entries: Entry[] };

describe("content profile corpus", () => {
  for (const entry of corpus.entries) {
    describe(entry.name, () => {
      const options = entry.name_field == null ? {} : { name: entry.name_field };

      it("canonicalizes to the pinned text", () => {
        const result = canonicalize(entry.source, entry.profile, options);
        expect(result.text).toBe(entry.canonical);
      });

      it("projects the pinned plain text", () => {
        expect(projectText(entry.source, entry.profile, options)).toBe(entry.plain);
      });

      it("reports the pinned normalizations", () => {
        const result = canonicalize(entry.source, entry.profile, options);
        expect(result.normalizations).toEqual(entry.normalizations);
      });

      it("is byte-stable on a second pass", () => {
        const once = canonicalize(entry.source, entry.profile, options).text;
        const twice = canonicalize(once, entry.profile, options).text;
        expect(twice).toBe(once);
      });
    });
  }
});
