// @vitest-environment node
/**
 * The manuscript's faces (design §6.5): the prose carries the manuscript's own
 * `lang`, and the shell answers with faces the reader's system cannot choose
 * for it. `web/globals.css` is read here the way `tokens.test.ts` reads it —
 * the text is the truth, no browser needed.
 *
 * Each `:lang()` rule opens with its token's base stack as `:root` declares
 * it, named families only and in the base's order, then adds the language's
 * Han families, then closes with the base's generic family. The prelude is
 * read from `:root`, never copied here: a family added to `:root` must reach
 * the rules or fail this suite. No generic family may sit ahead of a Han
 * family either — fontconfig resolves a generic against the system's whole
 * fallback list and would never consult the Han families after it.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const WEB = new URL("..", import.meta.url).pathname;
const CSS = readFileSync(join(WEB, "globals.css"), "utf8");

/** The five rules' languages a rule serves, by the first selector. */
const MANUSCRIPT_LANGUAGES = ["zh", "zh-Hant", "zh-Hans", "ja", "ko"] as const;

/** The Simplified row's Han families: the general rule's and the explicit
 *  `Hans` rule's alike (an explicit Simplified script keeps them in every
 *  region). */
const SIMPLIFIED_HAN = {
  ui: ['"PingFang SC"', '"Microsoft YaHei"', '"Noto Sans CJK SC"', '"Source Han Sans SC"'],
  serif: ['"Songti SC"', '"SimSun"', '"Noto Serif CJK SC"', '"Source Han Serif SC"'],
};

/**
 * The Han families each manuscript language adds, in the rule's order. The
 * Traditional row mirrors the Simplified one's four sources — Apple,
 * Microsoft, Noto CJK, Source Han — with their Traditional faces; CSS's
 * `:lang()` is extended filtering, so the Simplified rule would otherwise
 * answer a Traditional manuscript too, and the Traditional rule would answer
 * an explicit `zh-Hans` in a Traditional region, which is why the third
 * Chinese rule carries the Simplified row again, last.
 */
const HAN_FAMILIES: Record<(typeof MANUSCRIPT_LANGUAGES)[number], { ui: string[]; serif: string[] }> = {
  zh: SIMPLIFIED_HAN,
  "zh-Hant": {
    ui: ['"PingFang TC"', '"Microsoft JhengHei"', '"Noto Sans CJK TC"', '"Source Han Sans TC"'],
    serif: ['"Songti TC"', '"MingLiU"', '"Noto Serif CJK TC"', '"Source Han Serif TC"'],
  },
  "zh-Hans": SIMPLIFIED_HAN,
  ja: {
    ui: ['"Hiragino Sans"', '"Yu Gothic"', '"Meiryo"', '"Noto Sans CJK JP"'],
    serif: ['"Yu Mincho"', '"Hiragino Mincho ProN"', '"Noto Serif CJK JP"'],
  },
  ko: {
    ui: ['"Apple SD Gothic Neo"', '"Malgun Gothic"', '"Noto Sans CJK KR"'],
    serif: ['"AppleMyungjo"', '"Batang"', '"Noto Serif CJK KR"'],
  },
};

/** Every Han family the five rules name, once. */
const EVERY_HAN_FAMILY = [
  ...new Set(
    Object.values(HAN_FAMILIES).flatMap((stacks) => [...stacks.ui, ...stacks.serif]),
  ),
];

/** A rule's first selector's position in the stylesheet. */
function ruleStart(language: string): number {
  const single = CSS.indexOf(`:lang(${language}) {`);
  const listed = CSS.indexOf(`:lang(${language}),`);
  const start = single >= 0 ? single : listed;
  expect(start, `a rule whose first selector is :lang(${language})`).toBeGreaterThanOrEqual(0);
  return start;
}

/** A rule block, from its first selector to its close, normalized. */
function ruleBlock(language: string): string {
  const start = ruleStart(language);
  return CSS.slice(start, CSS.indexOf("}", start)).replace(/\s+/g, " ");
}

/** A rule's selector list, in declaration order. */
function selectorList(language: string): string[] {
  const block = ruleBlock(language);
  return block
    .slice(0, block.indexOf(" {"))
    .split(",")
    .map((selector) => selector.trim());
}

/** One declaration's value inside a rule block. */
function declaration(block: string, token: string): string {
  const start = block.indexOf(`${token}:`);
  return block.slice(start + token.length + 1, block.indexOf(";", start)).trim();
}

/** A value's families, in order. */
function families(value: string): string[] {
  return value.split(",").map((family) => family.trim());
}

/** The `:root` block's declaration of a token, normalized. */
function rootDeclaration(token: string): string {
  const start = CSS.indexOf(":root {");
  const root = CSS.slice(start, CSS.indexOf("}", start)).replace(/\s+/g, " ");
  return declaration(root, token);
}

/** The base token's named families, in the base's order, generic left out. */
function baseFamilies(token: string): string[] {
  return families(rootDeclaration(token)).filter(
    (family) => family !== "sans-serif" && family !== "serif",
  );
}

describe("the manuscript's language faces", () => {
  it.each(MANUSCRIPT_LANGUAGES)(
    "builds %s's declarations from the base stack, then its Han families, then the generic",
    (language) => {
      const block = ruleBlock(language);
      for (const [token, generic] of [
        ["--font-ui", "sans-serif"],
        ["--font-serif", "serif"],
      ] as const) {
        const han =
          token === "--font-ui" ? HAN_FAMILIES[language].ui : HAN_FAMILIES[language].serif;
        expect(families(declaration(block, token))).toEqual([
          ...baseFamilies(token),
          ...han,
          generic,
        ]);
      }
    },
  );

  it("scopes the Traditional rule to the script and the regions that imply it", () => {
    // `zh-CN`, `zh-SG`, `zh-Hans` and a bare `zh` stay on the Simplified rule.
    expect(selectorList("zh-Hant")).toEqual([
      ":lang(zh-Hant)",
      ":lang(zh-TW)",
      ":lang(zh-HK)",
      ":lang(zh-MO)",
    ]);
  });

  it("scopes the explicit-Hans rule to the script alone", () => {
    expect(selectorList("zh-Hans")).toEqual([":lang(zh-Hans)"]);
  });

  it("stands the three Chinese rules in cascade order — general, Traditional, explicit Hans", () => {
    // Equal specificity: position decides. The general rule stands first (after
    // the Traditional list it would take the unscripted Traditional tags back),
    // the Traditional rule after it, and the explicit-`Hans` rule last so a
    // `zh-Hans-TW` manuscript keeps the Simplified faces although the
    // Traditional list also matches it.
    expect(ruleStart("zh-Hant")).toBeGreaterThan(ruleStart("zh"));
    expect(ruleStart("zh-Hans")).toBeGreaterThan(ruleStart("zh-Hant"));
  });

  it("keeps the base stacks free of Han families", () => {
    for (const family of EVERY_HAN_FAMILY) expect(rootDeclaration("--font-ui")).not.toContain(family);
    for (const family of EVERY_HAN_FAMILY) expect(rootDeclaration("--font-serif")).not.toContain(family);
  });
});
