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

it("merges adjacent emphasis into one mark and one text node", () => {
  const document = canonicalize("_a_*b*", "entity-dossier/1").document;
  expect(document.children).toEqual([
    {
      type: "paragraph",
      children: [{ type: "emphasis", children: [{ type: "text", value: "ab" }] }],
    },
  ]);
});

const MARKER_PIECES = ["a", " ", "*", "_", "-", "+", "\n", "\\", "#", "1.", "---", ">"];

describe("generated marker soup", () => {
  for (const profile of ["scene-prose/1", "scene-prose/2", "entity-dossier/1"] as const) {
    it(`round-trips every marker combination for ${profile}`, () => {
      const combine = (size: number): string[][] => {
        if (size === 0) return [[]];
        return combine(size - 1).flatMap((prefix) =>
          MARKER_PIECES.map((piece) => [...prefix, piece]),
        );
      };
      for (const size of [1, 2, 3]) {
        for (const pieces of combine(size)) {
          const source = pieces.join("");
          const once = canonicalize(source, profile).text;
          expect(canonicalize(once, profile).text, JSON.stringify(source)).toBe(once);
        }
      }
    });
  }
});
