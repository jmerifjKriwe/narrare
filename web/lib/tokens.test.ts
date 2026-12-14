// @vitest-environment node
/**
 * The tokens' gate: the shell's colours are the design's, not ours.
 *
 * The norm is `docs/design/system/DESIGN.md` (light) and
 * `docs/design/stitch/dark-tokens.md` (dark, measured). This parses
 * `web/globals.css` and asserts that every pair the spec's §6.2 names
 * resolves to exactly those values, so a token cannot drift into a shade
 * the drafts never showed. `--card` follows the drafted shelf's parchment
 * surface `#FFF8F2` (spec §6.2's screen rule); DESIGN.md's frontmatter
 * `bg-card-light` was corrected to the same value under D15 (2026-12-14),
 * so the pair and the reference no longer diverge. The cover aliases in
 * `@theme inline` are gated too:
 * a utility reads the alias, and one pointed at another token's variable
 * would pass the pair gate and paint a wrong-coloured cover.
 *
 * The contrast table is the same measurement the axe leg makes, done here
 * where a failure names the pair instead of a selector: the ink, the ground
 * it rides and the bar it must clear. The cover's gate goes one step further
 * (R15): it composites each text role's ink over its ground at the dim the
 * component renders (`COVER_TEXT_DIMS` in cover.ts), so the AA promise covers
 * the dimmed render a reader actually sees, not just the full-ink token pair.
 */
import { readFileSync, readdirSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { describe, expect, it } from "vitest";
import {
  CHANNEL_TOKENS,
  COVER_TEXT_DIMS,
  type CoverChannel,
  type CoverTextDims,
} from "./cover/cover";

const WEB = new URL("..", import.meta.url).pathname;
const CSS = readFileSync(join(WEB, "globals.css"), "utf8");

/** The `:root` block's body — the shell's one token surface. */
function rootBlock(): string {
  const at = CSS.indexOf(":root {");
  if (at < 0) throw new Error("globals.css has no :root block");
  const open = CSS.indexOf("{", at);
  let depth = 0;
  for (let i = open; i < CSS.length; i += 1) {
    if (CSS[i] === "{") depth += 1;
    else if (CSS[i] === "}") {
      depth -= 1;
      if (depth === 0) return CSS.slice(open + 1, i);
    }
  }
  throw new Error("globals.css's :root block never closes");
}

/** The `@theme inline` block's body — the Tailwind aliases the utilities read. */
function themeBlock(): string {
  const at = CSS.indexOf("@theme inline {");
  if (at < 0) throw new Error("globals.css has no @theme inline block");
  const open = CSS.indexOf("{", at);
  let depth = 0;
  for (let i = open; i < CSS.length; i += 1) {
    if (CSS[i] === "{") depth += 1;
    else if (CSS[i] === "}") {
      depth -= 1;
      if (depth === 0) return CSS.slice(open + 1, i);
    }
  }
  throw new Error("globals.css's @theme inline block never closes");
}

/** The block's own declarations, name → value. CSS comments are stripped
 * first, so a commented-out declaration cannot witness a gate. */
function declarations(source: string): Record<string, string> {
  const found: Record<string, string> = {};
  const live = source.replace(/\/\*[\s\S]*?\*\//g, "");
  for (const match of live.matchAll(/(--[\w-]+)\s*:\s*([^;]+);/g)) {
    const name = match[1]!;
    const value = match[2]!;
    found[name.slice(2)] = value.replace(/\s+/g, " ").trim();
  }
  return found;
}

/** Split on the commas that separate a value's own parts, not a nested one's. */
function parts(value: string): string[] {
  const out: string[] = [];
  let depth = 0;
  let start = 0;
  for (let i = 0; i < value.length; i += 1) {
    const char = value[i];
    if (char === "(") depth += 1;
    else if (char === ")") depth -= 1;
    else if (char === "," && depth === 0) {
      out.push(value.slice(start, i).trim());
      start = i + 1;
    }
  }
  out.push(value.slice(start).trim());
  return out;
}

/**
 * The value as the theme resolves it: `light-dark()` folds to one side and
 * `var()` reads the token it names, so the measurement below runs against the
 * values the browser will actually paint.
 */
function resolve(
  value: string,
  theme: "light" | "dark",
  tokens: Record<string, string>,
  depth = 0,
): string {
  if (depth > 12) return value;
  const lightDark = /light-dark\(/.exec(value);
  if (lightDark) {
    const open = lightDark.index + "light-dark(".length;
    let close = open;
    let depthInner = 1;
    while (close < value.length && depthInner > 0) {
      if (value[close] === "(") depthInner += 1;
      else if (value[close] === ")") depthInner -= 1;
      close += 1;
    }
    const [light, dark] = parts(value.slice(open, close - 1));
    return resolve(
      value.slice(0, lightDark.index) + (theme === "light" ? light : dark) + value.slice(close),
      theme,
      tokens,
      depth + 1,
    );
  }
  const reference = /var\((--[\w-]+)\)/.exec(value);
  if (reference) {
    const referenceName = reference[1]!;
    const named = tokens[referenceName.slice(2)];
    if (named === undefined) return value;
    return resolve(
      value.replace(reference[0], resolve(named, theme, tokens, depth + 1)),
      theme,
      tokens,
      depth + 1,
    );
  }
  return value;
}

/** The token's value in one theme. */
function painted(tokens: Record<string, string>, name: string, theme: "light" | "dark"): string {
  const value = tokens[name];
  if (value === undefined) throw new Error(`globals.css has no --${name}`);
  return resolve(value, theme, tokens);
}

/** WCAG relative luminance of a hex colour. */
function luminance(hex: string): number {
  const value = hex.replace("#", "");
  if (!/^[0-9A-Fa-f]{6}$/.test(value)) throw new Error(`not a hex colour: ${hex}`);
  const channels = [0, 2, 4].map((at) => {
    const part = parseInt(value.slice(at, at + 2), 16) / 255;
    return part <= 0.04045 ? part / 12.92 : ((part + 0.055) / 1.055) ** 2.4;
  });
  const red = channels[0]!;
  const green = channels[1]!;
  const blue = channels[2]!;
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
}

/** The WCAG contrast ratio of two hex colours. */
function contrast(ink: string, ground: string): number {
  const [high, low] = [luminance(ink), luminance(ground)].sort((a, b) => b - a);
  return (high! + 0.05) / (low! + 0.05);
}

/**
 * The colour a dimmed text role actually paints: the ink composited over the
 * ground in sRGB, `dim * ink + (1 - dim) * ground` per channel, rounded to the
 * 8-bit value the screen shows. The pair gate measures full ink; this is the
 * colour the reader's eye meets at the rendered opacity.
 */
function dimmed(ink: string, ground: string, dim: number): string {
  const channels = (hex: string) => [0, 2, 4].map((at) => parseInt(hex.slice(at + 1, at + 3), 16));
  const from = channels(ink);
  const over = channels(ground);
  const mixed = from.map((value, i) => Math.round(dim * value + (1 - dim) * over[i]!));
  return `#${mixed.map((value) => value.toString(16).padStart(2, "0")).join("")}`;
}

/**
 * The pairs the spec's §6.2 names, light and dark: the norm's own values
 * (DESIGN.md for the light half, the measured dark half from
 * `dark-tokens.md`).
 */
const PAIRS: Record<string, [string, string]> = {
  // The page and its chrome: the parchment ground, the panel above it, the
  // card above that, and the wash between them.
  background: ["#F6F3ED", "#16140F"],
  foreground: ["#1E1B16", "#DFDEDA"],
  muted: ["#6E6B65", "#89867F"],
  panel: ["#FDFCF9", "#1C1914"],
  card: ["#FFF8F2", "#211F1A"],
  soft: ["#EFEBE2", "#2C2922"],
  border: ["#E0DEDA", "#35332D"],
  rule: ["#EEEBE5", "#302D28"],
  // The one action's colour and the ink that rides it; the keyboard's ring.
  primary: ["#743B1F", "#D39562"],
  "primary-foreground": ["#FAF8F5", "#1D140D"],
  focus: ["#8F4622", "#F2AD73"],
  // The surface ladder: the steps between the canvas and the card, and the
  // hairlines that separate them.
  surface: ["#FFF8F2", "#211F1A"],
  "surface-container-lowest": ["#FFFFFF", "#100E0A"],
  "surface-container-low": ["#FAF2EA", "#191611"],
  "surface-container": ["#F4EDE4", "#211F1A"],
  "surface-container-high": ["#EEE7DF", "#27241E"],
  "surface-container-highest": ["#E9E1D9", "#2E2A23"],
  "surface-variant": ["#E9E1D9", "#3A352C"],
  outline: ["#86736C", "#564E43"],
  "outline-variant": ["#D8C2B9", "#3D372E"],
  // The second voice: the terracotta-rose the design keeps for the surfaces
  // that are not the one action.
  secondary: ["#74584E", "#D7A892"],
  "secondary-foreground": ["#FFFFFF", "#3B1C10"],
  "secondary-container": ["#FED8CA", "#47291D"],
  "secondary-container-foreground": ["#795C52", "#FED8CA"],
  // The inverse pair: what a surface floating above the page dims the page
  // with, and the ink that rides on it.
  "inverse-surface": ["#33302B", "#EDE0D4"],
  "inverse-foreground": ["#F7F0E7", "#211F1A"],
  "inverse-primary": ["#FFB695", "#743B1F"],
  // The diagnostic states.
  success: ["#21763C", "#52D47E"],
  warning: ["#9A6100", "#E5A84B"],
  danger: ["#AC3031", "#F27474"],
  // The five areas' identity marks.
  "area-writing": ["#914F2F", "#D88D68"],
  "area-knowledge": ["#606127", "#B4B65B"],
  "area-chat": ["#3A637B", "#72A5C3"],
  "area-planning": ["#834D7E", "#C686C0"],
  "area-settings": ["#5A5549", "#ABA391"],
  // The book object's own grounds and inks: the covers keep their tones in
  // both themes, raised where the dark ground would swallow them.
  "cover-pale": ["#EEEBE5", "#E8E2D7"],
  "cover-pale-ink": ["#1E1B16", "#24211C"],
  "cover-sepia": ["#743B1F", "#5D2F17"],
  "cover-sepia-ink": ["#FFF8F2", "#FFF8F2"],
  "cover-ink": ["#24211C", "#181512"],
  "cover-ink-ink": ["#FFF8F2", "#DFDEDA"],
  "cover-slate": ["#3A637B", "#284457"],
  "cover-slate-ink": ["#FFF8F2", "#FFF8F2"],
  // The procedural cover's four genre grounds (cover-system spec, Sektion
  // 02): theme-constant in both halves, the spec's no-inversion rule
  // (Sektion 06) — a book keeps its pigment on the midnight shelf, and the
  // rim-light that keeps it off the canvas is the component's own.
  "cover-fantasy": ["#2C382E", "#2C382E"],
  "cover-fantasy-ink": ["#FFF8F2", "#FFF8F2"],
  "cover-romance": ["#633B3E", "#633B3E"],
  "cover-romance-ink": ["#FFF8F2", "#FFF8F2"],
  "cover-thriller": ["#1D2228", "#1D2228"],
  "cover-thriller-ink": ["#FFF8F2", "#FFF8F2"],
  "cover-fallback": ["#DFD7CB", "#DFD7CB"],
  "cover-fallback-ink": ["#1E1B16", "#1E1B16"],
  // The blind-deboss boundary's gold (cover-system spec, Sektion 01): the
  // draft's Tailwind amber-300, theme-constant like the genre grounds. Kept
  // in oklch — the value sits a hair outside sRGB, and a hex would clip its
  // red channel into a different gold. A decorative hairline that carries
  // no information of its own, so it has no contrast row (the outline
  // hairline's rule).
  "cover-deboss": ["oklch(87.9% 0.169 91.605)", "oklch(87.9% 0.169 91.605)"],
};

/** The shape ladder (spec §6.4): 4 px small controls, 8 px controls, 12 px surfaces. */
const RADII: Record<string, string> = {
  "radius-sm": "4px",
  "radius-control": "8px",
  "radius-surface": "12px",
  // The `xl` rung (12 px) names the surface tier where DESIGN.md names it
  // (D7/D15): it aliases --radius-surface until call sites spell the role.
  "radius-xl": "12px",
  // The names the app's call sites still spell; they alias the ladder's two
  // lower steps until the call sites move onto the role names.
  radius: "4px",
  "radius-lg": "8px",
};

/** The card's ambient shadow, per theme (DESIGN.md's layer tiers). */
const SHADOW_CARD = {
  light: ["0 1px 3px 0 rgba(44, 24, 16, 0.05)", "0 1px 2px -1px rgba(44, 24, 16, 0.03)"],
  dark: ["0 1px 3px 0 rgba(0, 0, 0, 0.35)"],
};

/**
 * Two pairs the norm itself puts below the bar are not in the table, and
 * their measured values are the ones to keep in mind: the muted ink on the
 * selection wash (4.46:1 light, 3.99:1 dark — the app keeps off it; a row's
 * ink on the wash is foreground ink, the rule the design docs draw —
 * `docs/design/system/DESIGN.md`, `dark-tokens.md`) and the hairline
 * outline (4.05:1 light, 2.25:1 dark — a rule that carries no information
 * of its own, and outside axe's A/AA rule set).
 */

/** The pairs the shell paints, and the bar each must clear. */
const TEXT_PAIRS: [string, string, number][] = [
  ["foreground", "background", 4.5],
  ["foreground", "panel", 4.5],
  ["foreground", "card", 4.5],
  ["foreground", "soft", 4.5],
  ["muted", "background", 4.5],
  ["muted", "panel", 4.5],
  ["muted", "card", 4.5],
  // The user-block menu's disabled row: the menu floats on the lowest
  // surface, and its muted ink rides it (W7's axe catch, fixed on the
  // tokens — the 60% dim it rode before composited to 2.6:1 dark).
  ["muted", "surface-container-lowest", 4.5],
  ["primary", "background", 4.5],
  ["primary", "card", 4.5],
  ["primary-foreground", "primary", 4.5],
  ["secondary-foreground", "secondary", 4.5],
  ["secondary-container-foreground", "secondary-container", 4.5],
  ["inverse-foreground", "inverse-surface", 4.5],
  ["success", "background", 4.5],
  ["success", "card", 4.5],
  ["warning", "background", 4.5],
  ["warning", "card", 4.5],
  ["danger", "background", 4.5],
  ["danger", "card", 4.5],
  ["cover-pale-ink", "cover-pale", 4.5],
  ["cover-sepia-ink", "cover-sepia", 4.5],
  ["cover-ink-ink", "cover-ink", 4.5],
  ["cover-slate-ink", "cover-slate", 4.5],
  ["cover-fantasy-ink", "cover-fantasy", 4.5],
  ["cover-romance-ink", "cover-romance", 4.5],
  ["cover-thriller-ink", "cover-thriller", 4.5],
  ["cover-fallback-ink", "cover-fallback", 4.5],
];

/** The marks that carry no text and still have to be seen: 3:1 (WCAG 1.4.11). */
const GRAPHICS_PAIRS: [string, string, number][] = [
  ["focus", "background", 3],
  ["focus", "card", 3],
  ["inverse-primary", "inverse-surface", 3],
  ["area-writing", "panel", 3],
  ["area-knowledge", "panel", 3],
  ["area-chat", "panel", 3],
  ["area-planning", "panel", 3],
  ["area-settings", "panel", 3],
  ["area-writing", "card", 3],
  ["area-knowledge", "card", 3],
  ["area-chat", "card", 3],
  ["area-planning", "card", 3],
  ["area-settings", "card", 3],
];

describe("the declarations reader", () => {
  it("strips CSS comments, so a commented-out declaration never witnesses a gate", () => {
    const source = [
      "--live: #FFF8F2;",
      "/* --single-line: #000000; */",
      "--beside: 4px; /* --trailing: #16140F; */",
      "/* a multi-line note",
      "   --buried: #743B1F;",
      "   that must not count */",
      "--after: 8px;",
    ].join("\n");
    expect(declarations(source)).toEqual({ live: "#FFF8F2", beside: "4px", after: "8px" });
  });
});

describe("the shell's tokens", () => {
  const tokens = declarations(rootBlock());

  it("resolves every pair to the norm's light and dark values", () => {
    const wrong: string[] = [];
    for (const [name, [light, dark]] of Object.entries(PAIRS)) {
      const value = tokens[name];
      if (value === undefined) {
        wrong.push(`--${name} is missing`);
        continue;
      }
      const paintedLight = painted(tokens, name, "light").toUpperCase();
      const paintedDark = painted(tokens, name, "dark").toUpperCase();
      // CSS colour values are case-insensitive: the oklch deboss gold reads
      // lowercase, the hex pairs uppercase; the comparison folds both.
      if (paintedLight !== light.toUpperCase())
        wrong.push(`--${name} light: ${paintedLight} ≠ ${light}`);
      if (paintedDark !== dark.toUpperCase())
        wrong.push(`--${name} dark: ${paintedDark} ≠ ${dark}`);
    }
    expect(wrong).toEqual([]);
  });

  it("carries the shape ladder of four, eight and twelve", () => {
    const wrong: string[] = [];
    for (const [name, expected] of Object.entries(RADII)) {
      const value = tokens[name];
      if (value === undefined) {
        wrong.push(`--${name} is missing`);
        continue;
      }
      const paintedValue = painted(tokens, name, "light");
      if (paintedValue !== expected) wrong.push(`--${name}: ${paintedValue} ≠ ${expected}`);
    }
    expect(wrong).toEqual([]);
  });

  it("carries the card's ambient shadow, per theme", () => {
    const value = tokens["shadow-card"];
    if (value === undefined) throw new Error("globals.css has no --shadow-card");
    // A fully transparent layer paints nothing: the dark shadow is the
    // design's one layer, whatever the token spells around it.
    const layers = (theme: "light" | "dark") =>
      parts(painted(tokens, "shadow-card", theme)).filter((layer) => !/transparent$/i.test(layer));
    expect(layers("light")).toEqual(SHADOW_CARD.light);
    expect(layers("dark")).toEqual(SHADOW_CARD.dark);
  });

  it("carries the brand serif once, as the token both surfaces read (R17)", () => {
    // One home for the stack: the prose surface consumes it here, the cover
    // title via `[font-family:var(--font-serif)]` (pinned in BookCover.test).
    expect(tokens["font-serif"]).toBe('"EB Garamond", Georgia, "Times New Roman", serif');
    expect(CSS).toContain("font-family: var(--font-serif);");
  });
});

describe("the cover's Tailwind aliases", () => {
  const aliases = declarations(themeBlock());

  it("points every cover token at its own variable", () => {
    const wrong: string[] = [];
    for (const name of Object.keys(PAIRS)) {
      if (!name.startsWith("cover-")) continue;
      const alias = `color-${name}`;
      const value = aliases[alias];
      if (value === undefined) {
        wrong.push(`--${alias} is missing`);
        continue;
      }
      const expected = `var(--${name})`;
      if (value !== expected) wrong.push(`--${alias}: ${value} ≠ ${expected}`);
    }
    expect(wrong).toEqual([]);
  });
});

describe("the shell's contrast table", () => {
  const tokens = declarations(rootBlock());

  it("clears AA on every pair the shell paints", () => {
    const wrong: string[] = [];
    for (const theme of ["light", "dark"] as const) {
      for (const [ink, ground, bar] of [...TEXT_PAIRS, ...GRAPHICS_PAIRS]) {
        const measured = contrast(
          painted(tokens, ink, theme),
          painted(tokens, ground, theme),
        );
        if (measured < bar) {
          wrong.push(`${theme}: ${ink} on ${ground} measures ${measured.toFixed(2)}:1 (needs ${bar})`);
        }
      }
    }
    expect(wrong).toEqual([]);
  });
});

describe("the cover's dimmed text (R15)", () => {
  const tokens = declarations(rootBlock());

  /** The dimmed roles a channel renders; the miniature keeps none of them. */
  const roles = (dims: CoverTextDims): Array<[string, number]> => [
    ["eyebrow", dims.eyebrow],
    ["author at wizard", dims.author.wizard],
    ["author at hero", dims.author.hero],
    ["author at shelf", dims.author.shelf],
    ["variant-2 foot", dims.foot],
  ];

  it("clears AA on every channel's dimmed roles in both themes", () => {
    const wrong: string[] = [];
    for (const theme of ["light", "dark"] as const) {
      for (const channel of Object.keys(CHANNEL_TOKENS) as CoverChannel[]) {
        const ground = painted(tokens, CHANNEL_TOKENS[channel].ground, theme);
        const ink = painted(tokens, CHANNEL_TOKENS[channel].ink, theme);
        for (const [role, dim] of roles(COVER_TEXT_DIMS[channel])) {
          const measured = contrast(dimmed(ink, ground, dim), ground);
          if (measured < 4.5) {
            wrong.push(
              `${theme} ${channel} ${role} at ${dim}: ${measured.toFixed(2)}:1 (needs 4.5)`,
            );
          }
        }
      }
    }
    expect(wrong).toEqual([]);
  });

  it("keeps every dim on the opacity scale the literal utilities emit", () => {
    const wrong: string[] = [];
    for (const [channel, dims] of Object.entries(COVER_TEXT_DIMS)) {
      for (const [role, dim] of roles(dims)) {
        const step = dim * 100;
        if (!(step > 0 && step <= 100 && Number.isInteger(step) && step % 5 === 0)) {
          wrong.push(`${channel} ${role}: ${dim} is not an opacity-<step> utility`);
        }
      }
    }
    expect(wrong).toEqual([]);
  });
});
// ---------------------------------------------------------------------------
// Task 3 foundations (D3/D4/D7/D10/D11/D12, owner decisions 2026-12-13):
// token-definition gates for the foundations the norm needs, kept separate
// from the corpus call-site ratchet below. Definitions fail before the
// globals.css values land and pass after; the ratchet is upper-bound against its per-file baseline (a count
// above baseline fails; cleaning a site never does) — except
// transition-all and BookCover, which sit at zero with no baseline
// entries and fail on any occurrence (Task 11).
// ---------------------------------------------------------------------------

/** The spacing tokens the layouts actually use (D7): DESIGN.md's frontmatter
 * spacing, implemented, plus the rail/dock/prose/container widths. The
 * rail's collapsed width is the code's 64 px (D15 prose-to-code). */
const SPACING: Record<string, string> = {
  "space-gutter": "1rem",
  "space-margin": "1.5rem",
  "space-xs": "0.25rem",
  "space-sm": "0.5rem",
  "space-md": "1rem",
  "space-lg": "1.5rem",
  "space-xl": "2rem",
  "space-rail-collapsed": "64px",
  "space-rail-expanded": "168px",
  "space-dock": "21rem",
  "space-prose-max": "34rem",
  "space-container-max": "75rem",
  "rail-width": "64px",
};

/** The overlay tier's shadow, theme-constant (the existing --overlay-shadow). */
const SHADOW_OVERLAY = [
  "0 20px 25px -5px oklch(0 0 0 / 0.1)",
  "0 8px 10px -6px oklch(0 0 0 / 0.1)",
];

/** The floating tier (D7): above the overlay, for the command palette and
 * floating bars that sit over dialogs. No call site yet — Task 4/5 consume. */
const SHADOW_FLOATING = [
  "0 24px 48px -12px oklch(0 0 0 / 0.18)",
  "0 8px 16px -8px oklch(0 0 0 / 0.12)",
];

/** The procedural cover's tactile tokens (D11 full tokenisation): the spine
 * creases, the dark rim and the cover shadow, formerly rgba() literals in
 * BookCover.tsx. Values are the spec's (Sektion 01, 147-178) — colours and
 * per-theme geometry verbatim. The shadow follows the standard
 * --shadow-card shape (aligned 2026-12-14, owner-approved): light-dark()
 * carries colours only (CSS Color 5), and the transparent-half trick
 * --shadow-card uses for its second layer is generalised — each theme's
 * geometry rides its own layers, transparent in the other half — so no
 * deviation remains. Per-theme offsets inside light-dark() are invalid CSS
 * browsers reject wholesale; the gate below pins both painted layer lists
 * exact and the offset sequences equal across themes, so that spelling
 * cannot return. */
const COVER_CREASE =
  "linear-gradient(90deg, rgba(0, 0, 0, 0.28) 0%, rgba(0, 0, 0, 0.12) 3%, rgba(255, 255, 255, 0.25) 5%, rgba(0, 0, 0, 0.08) 8%, transparent 14%)";
const COVER_CREASE_PALE =
  "linear-gradient(90deg, rgba(44, 24, 16, 0.2) 0%, rgba(44, 24, 16, 0.08) 3%, rgba(255, 255, 255, 0.6) 5%, rgba(44, 24, 16, 0.05) 8%, transparent 14%)";
const COVER_SHADOW_LIGHT = [
  "0 1px 2px rgba(44, 24, 16, 0.06)",
  "0 4px 12px rgba(44, 24, 16, 0.08)",
  "0 2px 4px transparent",
  "0 8px 24px transparent",
  "inset 1px 0 0 rgba(255, 255, 255, 0.15)",
  "inset -1px 0 0 rgba(0, 0, 0, 0.1)",
];
const COVER_SHADOW_DARK = [
  "0 1px 2px transparent",
  "0 4px 12px transparent",
  "0 2px 4px rgba(0, 0, 0, 0.6)",
  "0 8px 24px rgba(0, 0, 0, 0.45)",
  "inset 1px 0 0 rgba(255, 255, 255, 0.08)",
  "inset -1px 0 0 rgba(0, 0, 0, 0.4)",
];

/** The cover micro-type scale (D11): every px size BookCover's per-size
 * tables spelled arbitrarily, now a token the tables read through a
 * literal `[font-size:var(--cover-font-N)]` utility. */
const COVER_FONT_PX = [6, 7, 8, 9, 10, 11, 12, 14, 15, 16, 18, 20, 21, 24, 28];
/** The cover's right-edge radii, scaling with the book (R13). */
const COVER_RADIUS_PX = [2, 4, 5, 6];

describe("the foundation tokens (D7)", () => {
  const tokens = declarations(rootBlock());
  const theme = declarations(themeBlock());

  it("carries the spacing scale the layouts use, rail at the code's 64 px", () => {
    const wrong: string[] = [];
    for (const [name, expected] of Object.entries(SPACING)) {
      const value = tokens[name];
      if (value === undefined) {
        wrong.push(`--${name} is missing`);
        continue;
      }
      const paintedValue = painted(tokens, name, "light");
      if (paintedValue !== expected) wrong.push(`--${name}: ${paintedValue} ≠ ${expected}`);
    }
    expect(wrong).toEqual([]);
  });

  it("sets the type floor at the smallest DESIGN step, the eyebrow (11 px)", () => {
    // The floor is the eyebrow step itself (--text-eyebrow in @theme): the
    // full ladder is gated by value (reverting --text-hero to the pre-D15
    // 28px fails here), units are asserted (8px is not 8rem), and no step
    // may sit below the floor. Arbitrary px sizes are the ratchet's
    // micro-type pattern, not a step.
    const ladder: Record<string, string> = {
      "text-eyebrow": "0.6875rem",
      "text-meta": "0.75rem",
      "text-label": "0.8125rem",
      "text-body": "0.875rem",
      "text-emph": "0.9375rem",
      "text-title": "1.25rem",
      "text-hero": "1.875rem",
    };
    const wrong: string[] = [];
    for (const [name, expected] of Object.entries(ladder)) {
      if (theme[name] !== expected)
        wrong.push(`--${name}: ${theme[name] ?? "missing"} \u2260 ${expected}`);
    }
    expect(wrong).toEqual([]);
    const steps = Object.entries(theme).filter(
      ([name]) => name.startsWith("text-") && !name.includes("--"),
    );
    expect(steps.length).toBeGreaterThan(0);
    for (const [name, value] of steps) {
      const match = /^([\d.]+)(rem|px)$/.exec(value);
      if (!match) throw new Error(`--${name} has no rem/px unit: ${value}`);
      const rem = match[2] === "px" ? Number(match[1]) / 16 : Number(match[1]);
      if (!(rem >= 0.6875)) throw new Error(`--${name} sits below the type floor: ${value}`);
    }
  });

  it("binds the minimum word spacing to the five small steps only (#1222)", () => {
    // Plus Jakarta Sans's space glyph measures about 0.19em, which reads
    // glued at 11-15px on 1x DPI. Tailwind's --text-* namespace has no
    // word-spacing sub-token, so one unlayered rule binds the five small
    // steps; title and hero stay untouched.
    expect(tokens["word-space-min"]).toBe("0.06em");
    const live = CSS.replace(/\/\*[\s\S]*?\*\//g, "");
    // Top-level blocks only: brace depth 0 is one style rule or one at-rule.
    // A rule wrapped in @media/@supports/@layer/@container sits inside the
    // at-rule's block, so the scan below never treats it as top level.
    const blocks: { selector: string; body: string }[] = [];
    let depth = 0;
    let selectorStart = 0;
    let blockSelector = "";
    let bodyStart = 0;
    for (let i = 0; i < live.length; i += 1) {
      const char = live[i];
      if (char === "{") {
        if (depth === 0) {
          blockSelector = live.slice(selectorStart, i).trim();
          bodyStart = i + 1;
        }
        depth += 1;
      } else if (char === "}") {
        depth -= 1;
        if (depth === 0) {
          blocks.push({ selector: blockSelector, body: live.slice(bodyStart, i) });
          selectorStart = i + 1;
        }
      }
    }
    const rules: string[][] = [];
    for (const { selector, body } of blocks) {
      if (selector.startsWith("@") || body.includes("{")) continue;
      if (!/word-spacing\s*:\s*var\(--word-space-min\)\s*;/.test(body)) continue;
      rules.push(
        selector
          .split(",")
          .map((part) => part.trim())
          .filter(Boolean)
          .sort(),
      );
    }
    expect(rules).toEqual([
      [".text-body", ".text-emph", ".text-eyebrow", ".text-label", ".text-meta"],
    ]);
    const bound = rules.flat();
    for (const excluded of [".text-title", ".text-hero"]) {
      expect(bound).not.toContain(excluded);
    }
    // Code spaces are alignment/content: a top-level carve-out resets
    // pre/code beneath or carrying a small step, after the main rule.
    const mainAt = live.indexOf("word-spacing: var(--word-space-min)");
    const carveAt = live.indexOf("word-spacing: normal");
    expect(mainAt).toBeGreaterThanOrEqual(0);
    expect(carveAt).toBeGreaterThan(mainAt);
    const carveOuts = blocks.filter(
      ({ selector, body }) =>
        !selector.startsWith("@") &&
        !body.includes("{") &&
        /word-spacing\s*:\s*normal\s*;/.test(body),
    );
    expect(carveOuts).toHaveLength(1);
    const rawSelector = carveOuts[0]!.selector;
    const carveSelectors: string[] = [];
    let parens = 0;
    let carveStart = 0;
    for (let i = 0; i < rawSelector.length; i += 1) {
      if (rawSelector[i] === "(") parens += 1;
      else if (rawSelector[i] === ")") parens -= 1;
      else if (rawSelector[i] === "," && parens === 0) {
        carveSelectors.push(rawSelector.slice(carveStart, i).trim().replace(/\s+/g, " "));
        carveStart = i + 1;
      }
    }
    carveSelectors.push(rawSelector.slice(carveStart).trim().replace(/\s+/g, " "));
    const smallSteps = ["text-eyebrow", "text-meta", "text-label", "text-body", "text-emph"];
    const expectedClasses = smallSteps.map((name) => `.${name}`).sort();
    const partsOf = (group: string) => group.split(",").map((part) => part.trim().replace(/\s+/g, " "));
    let hasDescendant = false;
    let hasSelfCarrying = false;
    for (const selector of carveSelectors.filter(Boolean)) {
      const descendant = /^:is\(([^)]*)\)\s+:is\(([^)]*)\)$/.exec(selector);
      const selfCarrying = /^:is\(([^)]*)\):is\(([^)]*)\)$/.exec(selector);
      if (descendant) {
        expect(partsOf(descendant[1]!).sort()).toEqual(expectedClasses);
        expect(partsOf(descendant[2]!).sort()).toEqual(["code", "pre"]);
        hasDescendant = true;
      } else if (selfCarrying) {
        expect(partsOf(selfCarrying[1]!).sort()).toEqual(["code", "pre"]);
        expect(partsOf(selfCarrying[2]!).sort()).toEqual(expectedClasses);
        hasSelfCarrying = true;
      } else {
        throw new Error(`unexpected word-spacing carve-out selector: ${selector}`);
      }
    }
    expect(hasDescendant).toBe(true);
    expect(hasSelfCarrying).toBe(true);
  });

  it("carries the overlay and floating shadow tiers beside the card (D7)", () => {
    expect(parts(painted(tokens, "overlay-shadow", "light"))).toEqual(SHADOW_OVERLAY);
    expect(parts(painted(tokens, "overlay-shadow", "dark"))).toEqual(SHADOW_OVERLAY);
    expect(parts(painted(tokens, "floating-shadow", "light"))).toEqual(SHADOW_FLOATING);
    expect(parts(painted(tokens, "floating-shadow", "dark"))).toEqual(SHADOW_FLOATING);
    // The utility aliases: shadow-overlay (existing) and shadow-floating (D7)
    // point at their :root tokens, never at a second spelling of the value.
    expect(theme["shadow-overlay"]).toBe("var(--overlay-shadow)");
    expect(theme["shadow-floating"]).toBe("var(--floating-shadow)");
    expect(painted(tokens, "shadow-floating", "light")).toBe(
      painted(tokens, "floating-shadow", "light"),
    );
  });

  it("guards all motion behind prefers-reduced-motion (D4)", () => {
    // Comments stripped first (as declarations() does), then the media
    // block's own body extracted by brace matching: a commented-out guard,
    // or the declarations living outside the block, cannot pass.
    const live = CSS.replace(/\/\*[\s\S]*?\*\//g, "");
    const at = live.indexOf("@media (prefers-reduced-motion: reduce)");
    if (at < 0) throw new Error("globals.css has no prefers-reduced-motion guard");
    const open = live.indexOf("{", at);
    let depth = 0;
    let body = "";
    for (let i = open; i < live.length; i += 1) {
      if (live[i] === "{") depth += 1;
      else if (live[i] === "}") {
        depth -= 1;
        if (depth === 0) {
          body = live.slice(open + 1, i);
          break;
        }
      }
    }
    expect(body).toContain("animation-duration: 0.01ms !important;");
    expect(body).toContain("animation-iteration-count: 1 !important;");
    expect(body).toContain("transition-duration: 0.01ms !important;");
    expect(body).toContain("scroll-behavior: auto !important;");
  });

  it("carries the cover's crease, rim and shadow as tokens (D11)", () => {
    expect(painted(tokens, "cover-crease", "light")).toBe(COVER_CREASE);
    expect(painted(tokens, "cover-crease-pale", "light")).toBe(COVER_CREASE_PALE);
    expect(painted(tokens, "cover-rim", "light")).toBe("transparent");
    expect(painted(tokens, "cover-rim", "dark")).toBe("rgba(255, 255, 255, 0.08)");
    expect(parts(painted(tokens, "cover-shadow", "light"))).toEqual(COVER_SHADOW_LIGHT);
    expect(parts(painted(tokens, "cover-shadow", "dark"))).toEqual(COVER_SHADOW_DARK);
    // The aligned standard shape (2026-12-14): both geometries ride in
    // both halves with transparent colours in the other half (the
    // --shadow-card trick generalised), so the offset sequences match
    // across themes while the visible layers differ. Colour-agnostic:
    // strip the trailing rgba() or transparent from each layer.
    const offsets = (theme: "light" | "dark") =>
      parts(painted(tokens, "cover-shadow", theme)).map((layer) =>
        layer.replace(/\s*(rgba\([^)]*\)|transparent)$/, "").trim(),
      );
    expect(offsets("dark")).toEqual(offsets("light"));
    // The raw token's boundary: resolving erases the light-dark()
    // function boundary, so geometry spelled inside both arguments would
    // resolve to the same painted lists above while the browser rejects
    // the whole shadow (light-dark() takes colours only). Check each raw
    // layer ends in light-dark(<color>, <color>) before resolving.
    const layerColor =
      /^[^()]*light-dark\(\s*(?:rgba\([^()]*\)|transparent)\s*,\s*(?:rgba\([^()]*\)|transparent)\s*\)$/;
    for (const layer of parts(tokens["cover-shadow"]!)) {
      expect(layer).toMatch(layerColor);
    }
  });

  it("carries the cover micro-type and radius scales as tokens (D11)", () => {
    const wrong: string[] = [];
    for (const px of COVER_FONT_PX) {
      const name = `cover-font-${px}`;
      if (tokens[name] !== `${px}px`) wrong.push(`--${name}: ${tokens[name] ?? "missing"} ≠ ${px}px`);
    }
    for (const px of COVER_RADIUS_PX) {
      const name = `cover-radius-${px}`;
      if (tokens[name] !== `${px}px`) wrong.push(`--${name}: ${tokens[name] ?? "missing"} ≠ ${px}px`);
    }
    expect(wrong).toEqual([]);
  });

  it("keeps muted-on-soft a bounded exclusion for secondary text only (D10)", () => {
    // Meaning-carrying text moves to a passing pair: muted still clears AA
    // on the grounds it legitimately rides, and foreground ink on the soft
    // wash clears it in both themes.
    for (const themeName of ["light", "dark"] as const) {
      for (const [ink, ground] of [
        ["muted", "background"],
        ["muted", "panel"],
        ["muted", "card"],
        ["foreground", "soft"],
      ] as const) {
        const measured = contrast(painted(tokens, ink, themeName), painted(tokens, ground, themeName));
        if (measured < 4.5) {
          throw new Error(`${themeName}: ${ink} on ${ground} measures ${measured.toFixed(2)}:1`);
        }
      }
      // The bounded exclusion itself, measured and named: below AA in both
      // themes, allowed only where the muted text is genuinely secondary
      // (hints, meta) — never for text that carries meaning (D10).
      const excluded = contrast(
        painted(tokens, "muted", themeName),
        painted(tokens, "soft", themeName),
      );
      expect(excluded).toBeLessThan(4.5);
      // The second named exclusion: the outline hairline on the page ground
      // (4.05:1 light, 2.25:1 dark) — a rule carrying no information of its
      // own, outside axe's A/AA set. Measured here so the exclusion stays
      // named; it is never gated as a pass.
      const outline = contrast(
        painted(tokens, "outline", themeName),
        painted(tokens, "background", themeName),
      );
      expect(outline).toBeLessThan(4.5);
    }
  });
});

// ---------------------------------------------------------------------------
// The corpus call-site ratchet (D12, Task 3; transition-all from #1388,
// Task 4): upper-bound against the per-file baseline below, re-measured
// on the final tree at branch close. A file may drop below its baseline
// freely (cleaning a site never fails); a count above the baseline — or any
// occurrence in a file the baseline does not name — fails. Two patterns
// sit at zero with no baseline entries, so any occurrence fails:
// transition-all (Task 11 burned the last 16 writing sites to zero and
// closed #1388 — see the Motion norm in DESIGN.md) and every pattern in
// BookCover.tsx (fully tokenised under D11). The remaining patterns
// keep their upper-bound baselines: seams migrated call sites in the
// files they touched, but corpus-wide zero was not reached for
// micro-type, shadows or radii — the baseline stands as the standing
// upper bound (recorded at branch close, Task 11).
// Patterns are quoted here so a failure names the rule it broke.
// ---------------------------------------------------------------------------

const RATCHET_PATTERNS: Record<string, RegExp> = {
  // Arbitrary px text sizes: DESIGN steps + cover tokens only (D7/D11).
  "micro-type": /text-\[\d+(?:\.\d+)?px\]/g,
  // Shadow vocabulary outside the card/overlay/floating tiers (D7).
  "banned-shadow": /\bshadow-(?:sm|md|lg|xl|2xl|inner|xs|none)\b/g,
  "arbitrary-shadow": /shadow-\[|\[box-shadow:(?!var\()/g,
  // Bare `rounded` and the Tailwind radius scale: radii spell their role
  // token -- rounded-[var(--radius-*)] / rounded-[var(--cover-radius-*)] --
  // or rounded-full for pills (D7/D15).
  "bare-rounded": /(?:^|[^A-Za-z0-9-])rounded(?![A-Za-z0-9-])/g,
  "scale-rounded": /\brounded(?:-(?:tr|tl|br|bl|ss|se|es|ee|t|r|b|l|s|e))?-(?:sm|md|lg|xl|2xl|3xl)\b/g,
  "arbitrary-rounded": /rounded(?:-(?:tr|tl|br|bl|ss|se|es|ee|t|r|b|l|s|e))?-\[(?!var\()/g,
  // Raw rgba() literals in sources: colours ride tokens (D11 for covers;
  // the remaining sites migrate in their seams, Tasks 6 and 10).
  "rgba-literal": /rgba\(/g,
  // transition-all (#1388, Task 4): a transition names its properties
  // (`transition-colors`, `transition-[width,translate,visibility]`);
  // `transition-all` also animates whatever a later edit adds silently.
  "transition-all": /\btransition-all\b/g,
  // Variant-prefixed small-step utilities (#1222): the word-spacing rule
  // binds the bare .text-* classes only, so a prefix (focus:, hover:, md:,
  // data-[...]:) compiles to a selector the rule never matches.
  "prefixed-small-step": /(?:[^\s:"'`]+:)+text-(?:eyebrow|meta|label|body|emph)\b/g,
};

/** Per-file upper bounds, re-measured on the final tree at branch close
 * (Task 11): every allowance equals the count the migration seams left
 * in that file, so cleaning a site buys no resurrection headroom.
 * Paths are relative to the repo root, POSIX separators. Renaming a
 * baselined file moves its entry to the new path — allowances are
 * path-keyed and a new path starts at zero (the existence test below
 * fails on entries whose file no longer exists). transition-all
 * carries no entries: at zero since Task 11 it fails on any occurrence
 * (its Task 4 baseline was 73 sites in 44 files, #1388). */
const RATCHET_BASELINE: Record<string, Partial<Record<string, number>>> = {
  "app/capabilities/knowledge/web/DossiersPage.tsx": { "micro-type": 4, "bare-rounded": 3 },
  "app/capabilities/knowledge/web/EntityDossier.tsx": { "micro-type": 2, "banned-shadow": 1, "bare-rounded": 8 },
  "app/capabilities/knowledge/web/KnowledgeDock.tsx": { "micro-type": 19, "banned-shadow": 2, "bare-rounded": 9, "scale-rounded": 5 },
  "app/capabilities/knowledge/web/LoreGraphPage.tsx": { "micro-type": 5, "bare-rounded": 3 },
  "app/capabilities/knowledge/web/SourcesPage.tsx": { "micro-type": 1, "banned-shadow": 3, "bare-rounded": 6 },
  "app/capabilities/knowledge/web/SuggestedMark.tsx": { "micro-type": 1, "bare-rounded": 1 },
  "app/capabilities/knowledge/web/dialogPrimitives.tsx": { "banned-shadow": 2, "bare-rounded": 6, "scale-rounded": 3 },
  "app/capabilities/knowledge/web/entityCreate/ChipInput.tsx": { "micro-type": 2, "bare-rounded": 2 },
  "app/capabilities/knowledge/web/entityCreate/EntityCreateDialog.tsx": { "micro-type": 3, "banned-shadow": 1, "bare-rounded": 6, "scale-rounded": 1 },
  "app/capabilities/knowledge/web/entityCreate/RelationRows.tsx": { "micro-type": 7, "bare-rounded": 4 },
  "app/capabilities/knowledge/web/interview/Composer.tsx": { "micro-type": 3, "bare-rounded": 2 },
  "app/capabilities/knowledge/web/interview/EntityInterview.tsx": { "micro-type": 2, "banned-shadow": 1, "bare-rounded": 6 },
  "app/capabilities/knowledge/web/interview/ProposalCard.tsx": { "micro-type": 5, "bare-rounded": 3 },
  "app/capabilities/knowledge/web/interview/SessionList.tsx": { "micro-type": 6, "bare-rounded": 4 },
  "app/capabilities/knowledge/web/interview/Transcript.tsx": { "micro-type": 17, "bare-rounded": 12 },
  "app/capabilities/knowledge/web/interview/TypeChooser.tsx": { "micro-type": 1, "bare-rounded": 2 },
  "app/capabilities/knowledge/web/relationDialogs.tsx": { "micro-type": 1, "bare-rounded": 2 },
  "app/capabilities/planning/web/CausalityPage.tsx": { "micro-type": 14, "banned-shadow": 6 },
  "app/capabilities/planning/web/StoryboardPage.tsx": { "micro-type": 9, "banned-shadow": 3, "bare-rounded": 3 },
  "app/capabilities/planning/web/TimelinePage.tsx": { "micro-type": 4, "banned-shadow": 1, "bare-rounded": 1, "arbitrary-rounded": 1 },
  "app/capabilities/planning/web/confirmDialogs.tsx": { "banned-shadow": 2, "bare-rounded": 2 },
  "app/capabilities/planning/web/linkDialog.tsx": { "bare-rounded": 1 },
  "app/capabilities/planning/web/remapDialog.tsx": { "banned-shadow": 1, "bare-rounded": 1, "scale-rounded": 2 },
  "app/capabilities/planning/web/sceneDrillIn.tsx": { "micro-type": 10, "banned-shadow": 7, "bare-rounded": 2, "scale-rounded": 2 },
  "app/capabilities/planning/web/sceneEditDialog.tsx": { "banned-shadow": 1, "bare-rounded": 2 },
  "app/capabilities/planning/web/storyboardPrimitives.tsx": { "scale-rounded": 4 },
  "app/capabilities/planning/web/timelinePrimitives.tsx": { "banned-shadow": 2, "bare-rounded": 2, "scale-rounded": 3 },
  "app/capabilities/prompts/web/PromptEditor.tsx": { "micro-type": 3, "banned-shadow": 6, "bare-rounded": 19, "scale-rounded": 3 },
  "app/capabilities/prompts/web/PromptsPage.tsx": { "banned-shadow": 4, "bare-rounded": 8, "scale-rounded": 4 },
  "app/capabilities/prompts/web/liveTest.tsx": { "banned-shadow": 3, "bare-rounded": 2, "scale-rounded": 1 },
  "app/capabilities/settings/web/AtelierDefaultsForm.tsx": { "micro-type": 1, "banned-shadow": 4, "bare-rounded": 5, "scale-rounded": 4 },
  "app/capabilities/settings/web/SettingsPage.tsx": { "micro-type": 4, "banned-shadow": 2, "bare-rounded": 6, "scale-rounded": 8 },
  "app/capabilities/settings/web/UpdatesSection.tsx": { "micro-type": 1, "banned-shadow": 2, "bare-rounded": 2, "scale-rounded": 1 },
  "app/capabilities/settings/web/ai-rules/AiRulesPage.tsx": { "banned-shadow": 6, "bare-rounded": 11, "scale-rounded": 3 },
  "app/capabilities/settings/web/ai-rules/DeleteConfirmDialog.tsx": { "banned-shadow": 1, "scale-rounded": 1 },
  "app/capabilities/settings/web/ai-rules/catalogCard.tsx": { "banned-shadow": 1, "bare-rounded": 2 },
  "app/capabilities/settings/web/ai-rules/diagnoseSection.tsx": { "micro-type": 1, "banned-shadow": 5, "bare-rounded": 3, "scale-rounded": 4 },
  "app/capabilities/settings/web/ai-rules/embeddingSection.tsx": { "banned-shadow": 5, "bare-rounded": 1, "scale-rounded": 1 },
  "app/capabilities/settings/web/ai-rules/embeddingShared.tsx": { "banned-shadow": 1, "bare-rounded": 2 },
  "app/capabilities/settings/web/ai-rules/endpointFormCard.tsx": { "banned-shadow": 1, "bare-rounded": 1 },
  "app/capabilities/settings/web/ai-rules/modelsSection.tsx": { "banned-shadow": 3, "bare-rounded": 4, "scale-rounded": 3 },
  "app/capabilities/settings/web/ai-rules/providerShared.tsx": { "bare-rounded": 1 },
  "app/capabilities/settings/web/ai-rules/providersSection.tsx": { "banned-shadow": 5, "bare-rounded": 9, "scale-rounded": 4 },
  "app/capabilities/settings/web/ai-rules/tasksSection.tsx": { "micro-type": 3, "bare-rounded": 5, "scale-rounded": 2 },
  "app/capabilities/settings/web/profileForm.tsx": { "micro-type": 3, "banned-shadow": 2, "bare-rounded": 3, "scale-rounded": 2 },
  "app/capabilities/setup/web/WelcomePage.tsx": { "micro-type": 2, "banned-shadow": 12, "bare-rounded": 9, "scale-rounded": 2 },
  "app/capabilities/setup/web/WizardHeader.tsx": { "micro-type": 2, "banned-shadow": 5, "bare-rounded": 5, "scale-rounded": 2 },
  "app/capabilities/setup/web/steps/AiRulesStep.tsx": { "micro-type": 1, "banned-shadow": 7, "bare-rounded": 1, "scale-rounded": 9 },
  "app/capabilities/setup/web/steps/BasisStep.tsx": { "micro-type": 7, "banned-shadow": 9, "bare-rounded": 13, "scale-rounded": 3 },
  "app/capabilities/setup/web/steps/ConnectionStep.tsx": { "banned-shadow": 3, "scale-rounded": 1 },
  "app/capabilities/setup/web/steps/ProvisioningStep.tsx": { "micro-type": 2, "banned-shadow": 4, "scale-rounded": 8 },
  "app/capabilities/setup/web/steps/StructureStep.tsx": { "micro-type": 3, "banned-shadow": 12, "bare-rounded": 7, "scale-rounded": 9 },
  "app/capabilities/setup/web/steps/connection/EmbeddingFace.tsx": { "banned-shadow": 1, "bare-rounded": 4, "scale-rounded": 2 },
  "app/capabilities/setup/web/steps/connection/LlmFace.tsx": { "banned-shadow": 1, "bare-rounded": 1, "scale-rounded": 1 },
  "app/capabilities/writing/web/BookSettings.tsx": { "banned-shadow": 2, "bare-rounded": 15, "scale-rounded": 2 },
  "app/capabilities/writing/web/EditorColumn.tsx": { "micro-type": 8, "banned-shadow": 2, "bare-rounded": 5, "scale-rounded": 3 },
  "app/capabilities/writing/web/ExplorerColumn.tsx": { "micro-type": 9, "banned-shadow": 2, "bare-rounded": 3, "scale-rounded": 3 },
  "app/capabilities/writing/web/GoalSetter.tsx": { "scale-rounded": 1 },
  "app/capabilities/writing/web/InspectorDock.tsx": { "micro-type": 9, "banned-shadow": 1, "bare-rounded": 5, "scale-rounded": 3 },
  "app/capabilities/writing/web/LoreGraphDock.tsx": { "micro-type": 5, "bare-rounded": 6, "scale-rounded": 4 },
  "app/capabilities/writing/web/NewBookDialog.tsx": { "micro-type": 1, "banned-shadow": 4, "bare-rounded": 10, "scale-rounded": 2 },
  "app/capabilities/writing/web/PromptBar.tsx": { "micro-type": 1, "banned-shadow": 1, "bare-rounded": 1, "scale-rounded": 4 },
  "app/capabilities/writing/web/SceneEditor.tsx": { "micro-type": 4, "banned-shadow": 2, "bare-rounded": 8 },
  "app/capabilities/writing/web/SceneSplit.tsx": { "micro-type": 4, "banned-shadow": 1, "bare-rounded": 6, "scale-rounded": 1 },
  "app/capabilities/writing/web/ShelfBanner.tsx": { "banned-shadow": 2, "scale-rounded": 4 },
  "app/capabilities/writing/web/ShelfBookCard.tsx": { "banned-shadow": 2, "scale-rounded": 2 },
  "app/capabilities/writing/web/ShelfEmpty.tsx": { "micro-type": 1, "banned-shadow": 5, "bare-rounded": 1, "scale-rounded": 6 },
  "app/capabilities/writing/web/ShelfHero.tsx": { "banned-shadow": 3, "scale-rounded": 3 },
  "app/capabilities/writing/web/ShelfPage.tsx": { "banned-shadow": 3, "bare-rounded": 1, "scale-rounded": 5 },
  "app/capabilities/writing/web/ShelfQuickMenu.tsx": { "banned-shadow": 5, "bare-rounded": 4, "scale-rounded": 5 },
  "app/capabilities/writing/web/ShelfSearch.tsx": { "micro-type": 1, "banned-shadow": 5, "bare-rounded": 3, "scale-rounded": 8 },
  "app/capabilities/writing/web/ShelfSearchEmpty.tsx": { "banned-shadow": 2, "scale-rounded": 2 },
  "app/capabilities/writing/web/ShelfStates.tsx": { "banned-shadow": 2, "bare-rounded": 1, "scale-rounded": 7, "arbitrary-rounded": 2 },
  "app/capabilities/writing/web/StatisticsBooks.tsx": { "scale-rounded": 3 },
  "app/capabilities/writing/web/StatisticsChart.tsx": { "banned-shadow": 1, "scale-rounded": 3 },
  "app/capabilities/writing/web/StatisticsPage.tsx": { "banned-shadow": 1, "scale-rounded": 5 },
  "app/capabilities/writing/web/StatisticsStrip.tsx": { "scale-rounded": 1 },
  "app/capabilities/writing/web/StatisticsWindowSwitch.tsx": { "scale-rounded": 2 },
  "app/capabilities/writing/web/TreeDialogs.tsx": { "micro-type": 1, "banned-shadow": 2, "bare-rounded": 6, "scale-rounded": 3 },
  "app/capabilities/writing/web/TreeMenu.tsx": { "banned-shadow": 1, "bare-rounded": 4, "scale-rounded": 1 },
  "app/capabilities/writing/web/WorkspacePage.tsx": { "micro-type": 3, "bare-rounded": 7, "scale-rounded": 2 },
  "app/capabilities/writing/web/WorkspaceStates.tsx": { "micro-type": 2, "banned-shadow": 2, "bare-rounded": 6, "scale-rounded": 2 },
  "app/capabilities/writing/web/ZenMode.tsx": { "micro-type": 3, "banned-shadow": 5, "bare-rounded": 1, "scale-rounded": 4 },
  "app/capabilities/writing/web/chat/ChatDock.tsx": { "micro-type": 20, "bare-rounded": 18 },
  "app/capabilities/writing/web/explorerCards.tsx": { "micro-type": 7, "bare-rounded": 2, "scale-rounded": 3 },
  "app/capabilities/writing/web/explorerRows.tsx": { "micro-type": 4, "banned-shadow": 2, "arbitrary-shadow": 2, "bare-rounded": 6, "scale-rounded": 2 },
  "app/capabilities/writing/web/ghostFaces.tsx": { "micro-type": 6, "banned-shadow": 2, "bare-rounded": 4, "scale-rounded": 2 },
  "app/capabilities/writing/web/passageDialogs.tsx": { "micro-type": 4, "banned-shadow": 1, "bare-rounded": 7, "scale-rounded": 3 },
  "app/capabilities/writing/web/sinkPlugin.ts": { "bare-rounded": 2 },
  "web/components/ChromeFrame.tsx": { "bare-rounded": 1 },
  "web/components/HelpCentreDialog.tsx": { "bare-rounded": 3, "scale-rounded": 1 },
  "web/components/IconRail.tsx": { "micro-type": 7, "banned-shadow": 1, "bare-rounded": 7, "scale-rounded": 10 },
  "web/components/ReleaseNotesDialog.tsx": { "bare-rounded": 3, "scale-rounded": 1 },
  "web/components/SettingsHub.tsx": { "banned-shadow": 2 },
  "web/components/TopBar.tsx": { "micro-type": 10, "bare-rounded": 13, "scale-rounded": 1 },
  "web/components/UpdateBanner.tsx": { "bare-rounded": 2, "scale-rounded": 1 },
  "web/components/markdownComponents.tsx": { "bare-rounded": 2 },
  "web/lib/language.tsx": { "banned-shadow": 1, "bare-rounded": 6, "scale-rounded": 2 },
  "web/routes/__root.tsx": { "bare-rounded": 1 },
  "web/ui/aiOffDialog.tsx": { "banned-shadow": 1 },
  "web/ui/card.tsx": { "micro-type": 1 },
  "web/ui/modalKeys.tsx": { "bare-rounded": 1 },
  "web/ui/toast.tsx": { "bare-rounded": 1, "scale-rounded": 1 },
};

const REPO = join(WEB, "..");

/** Every non-test .ts/.tsx source the ratchet scans: the shell's web/ and
 * each capability's web/ tree. Generated catalogs are excluded (they are
 * written by `just generate`, never hand-spelled). */
function corpusFiles(): string[] {
  const roots = [WEB, join(REPO, "app", "capabilities")];
  const found: string[] = [];
  const walk = (dir: string): void => {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      if (entry.name === "node_modules" || entry.name === "generated") continue;
      const full = join(dir, entry.name);
      if (entry.isDirectory()) {
        walk(full);
      } else if (
        (entry.name.endsWith(".ts") || entry.name.endsWith(".tsx")) &&
        !entry.name.includes(".test.") &&
        !entry.name.includes(".spec.")
      ) {
        found.push(full);
      }
    }
  };
  for (const root of roots) walk(root);
  return found.sort();
}

/**
 * The class-bearing text of a source: the contents of its string and
 * template literals only. Comments and code identifiers never count — a
 * JS variable named `rounded` is not a bare utility, and a JSDoc word is
 * not a call site — so the ratchet judges only what could reach the
 * browser as a class. Template `${...}` expressions are code: strings
 * nested inside them are collected, the expression code itself is not.
 * Single/double-quoted strings end at newline (JS law) unless opened
 * right after `=` — a JSX attribute literal, which may span lines —
 * which also bounds a JSX-text apostrophe to its own line. Regex literals are consumed
 * whole in code (prev-token heuristic): a `/` after an operator, opener
 * or keyword opens one, after an operand it divides — so a regex body
 * holding `/*`, a backtick or a quote never desyncs the frame stack.
 */
function stringContents(source: string): string {
  const parts: string[] = [];
  let current = "";
  const flush = (): void => {
    parts.push(current);
    current = "";
  };
  // Previous-significant-token tracking for the regex/division call.
  // Whitespace never clears the last token, so `return /re/` still reads
  // as the keyword `return` when the slash arrives.
  let prevWord = "";
  let prevChar = "";
  const REGEX_KEYWORDS = new Set([
    "return",
    "typeof",
    "case",
    "delete",
    "void",
    "new",
    "in",
    "instanceof",
    "do",
    "else",
    "yield",
    "await",
  ]);
  const regexAllowed = (): boolean =>
    REGEX_KEYWORDS.has(prevWord) ||
    (!prevWord && (prevChar === "" || "(,=:[!&|?{;+-*%^~<>".includes(prevChar)));
  const noteCode = (c: string): void => {
    if (/[A-Za-z0-9_$]/.test(c)) {
      prevWord += c;
      prevChar = c;
    } else if (!/\s/.test(c)) {
      prevChar = c;
      prevWord = "";
    }
  };
  const operand = (): void => {
    prevChar = ")";
    prevWord = "";
  };
  type Frame =
    | { kind: "code"; braces: number }
    | { kind: "template" }
    | { kind: "string"; quote: string; attr: boolean };
  const stack: Frame[] = [{ kind: "code", braces: 0 }];
  const top = (): Frame => stack[stack.length - 1]!;
  let i = 0;
  while (i < source.length) {
    const frame = top();
    const ch = source[i]!;
    if (frame.kind === "string") {
      if (ch === "\\") {
        current += source.slice(i, i + 2);
        i += 2;
      } else if (ch === frame.quote) {
        stack.pop();
        flush();
        operand();
        i += 1;
      } else if (ch === "\n" && !frame.attr) {
        stack.pop();
        flush();
        operand();
      } else {
        current += ch;
        i += 1;
      }
      continue;
    }
    if (frame.kind === "template") {
      if (ch === "\\") {
        current += source.slice(i, i + 2);
        i += 2;
      } else if (ch === "`") {
        stack.pop();
        flush();
        operand();
        i += 1;
      } else if (ch === "$" && source[i + 1] === "{") {
        flush();
        stack.push({ kind: "code", braces: 0 });
        prevChar = "(";
        prevWord = "";
        i += 2;
      } else {
        current += ch;
        i += 1;
      }
      continue;
    }
    // Code frame: regex literals are consumed whole (their bodies may
    // hold a backtick or a quote; a slash-star opener is never a regex —
    // no valid pattern starts with a quantifier — so comments keep it),
    // then comments skipped whole, strings
    // and templates opened, and braces tracked so a template expression's
    // closing brace pops back to the template it came from.
    // JSX closing tags (`</name>`, `</>`): the slash is a tag close,
    // never a regex opener — even though `<` precedes it. Without this
    // the "regex" runs to the next slash or end of line and swallows
    // the next sibling's attribute strings on the same line.
    if (ch === "<" && source[i + 1] === "/") {
      const closeTag = source.slice(i).match(/^<\/(?:[A-Za-z][\w.]*)?\s*>/);
      if (closeTag) {
        i += closeTag[0].length;
        operand();
        continue;
      }
    }
    if (ch === "/" && source[i + 1] !== "/" && source[i + 1] !== "*" && regexAllowed()) {
      i += 1;
      let inClass = false;
      while (i < source.length) {
        const rc = source[i]!;
        if (rc === "\\") {
          i += 2;
          continue;
        }
        if (rc === "\n") break;
        if (inClass) {
          if (rc === "]") inClass = false;
        } else if (rc === "[") inClass = true;
        else if (rc === "/") {
          i += 1;
          break;
        }
        i += 1;
      }
      while (i < source.length && /[a-z]/i.test(source[i]!)) i += 1;
      operand();
    } else if (ch === "/" && source[i + 1] === "/") {
      const end = source.indexOf("\n", i);
      i = end < 0 ? source.length : end;
    } else if (ch === "/" && source[i + 1] === "*") {
      const end = source.indexOf("*/", i + 2);
      i = end < 0 ? source.length : end + 2;
    } else if (ch === '"' || ch === "'") {
      // A quote right after `=` opens an attribute/assignment value. A
      // JS string cannot span a newline (syntax error), so the only
      // strings that legitimately continue past one are JSX attribute
      // literals — those stay whole (attr); every other string still
      // ends at the newline, which is also the resync after an
      // apostrophe in JSX text.
      stack.push({ kind: "string", quote: ch, attr: prevChar === "=" });
      operand();
      i += 1;
    } else if (ch === "`") {
      stack.push({ kind: "template" });
      operand();
      i += 1;
    } else if (ch === "{") {
      frame.braces += 1;
      noteCode(ch);
      i += 1;
    } else if (ch === "}") {
      if (frame.braces === 0 && stack.length > 1) {
        stack.pop();
        operand();
      } else {
        frame.braces -= 1;
        noteCode(ch);
      }
      i += 1;
    } else {
      noteCode(ch);
      i += 1;
    }
  }
  flush();
  return parts.join("\n");
}
/** Occurrence counts per ratchet pattern in one source file's string
 * literals (see stringContents): comments and code identifiers never count. */
function ratchetCounts(file: string): Record<string, number> {
  const source = stringContents(readFileSync(file, "utf8"));
  const counts: Record<string, number> = {};
  for (const [name, pattern] of Object.entries(RATCHET_PATTERNS)) {
    pattern.lastIndex = 0;
    const count = source.match(pattern)?.length ?? 0;
    if (count > 0) counts[name] = count;
  }
  return counts;
}

describe("the ratchet lexer", () => {
  it("consumes regex literals instead of desyncing on /* or a backtick inside them", () => {
    // The [*`] case (HelpCentreDialog) and the bare-backtick case
    // (serialize.ts): a regex body must never open a comment or template,
    // and a division slash must never open a regex. Only cls's literal
    // and the nested template string carry the word.
    const source = [
      'const a = heading.replace(/[*`]/g, "");',
      "const b = text.replace(/`/g, \"\");",
      'const cls = "rounded";',
      "const half = total / 2;",
      "// rounded in a line comment",
      "/* rounded in a block comment */",
      'const t = `x ${"rounded"} ${FOCUS} y`;',
    ].join("\n");
    expect(stringContents(source).match(/rounded/g)).toHaveLength(2);
  });

  it("sees the class string after a JSX closing tag on the same line", () => {
    // The Greptile shape: `</span>` must not open a regex that swallows
    // the sibling element's className.
    const source = '<><span>x</span><div className="transition-all" /></>';
    expect(stringContents(source).match(/transition-all/g)).toHaveLength(1);
  });

  it("sees the class string on the button right after a closing tag", () => {
    // The HeyDeer shape: everything up to the slash in `</button>` is
    // attribute, not regex body.
    const source = 'const x = <><span>x</span><button className="transition-all">Go</button></>;';
    expect(stringContents(source).match(/transition-all/g)).toHaveLength(1);
  });

  it("keeps a multiline JSX attribute value whole", () => {
    // JSX attribute literals may span lines (unlike JS strings): the
    // class after the line break is still attribute content.
    const source = [
      'const x = <div className="flex',
      '  transition-all" />;',
    ].join("\n");
    expect(stringContents(source).match(/transition-all/g)).toHaveLength(1);
  });

  it("still ends an ordinary string at the newline (JSX text apostrophe resync)", () => {
    const source = [
      "const x = <p>don't stop</p>;",
      "const c = 'rounded';",
    ].join("\n");
    expect(stringContents(source).match(/rounded/g)).toHaveLength(1);
  });
});
describe("the corpus call-site ratchet (D12 upper bound; transition-all zero)", () => {
  it("never exceeds the per-file baseline; transition-all and BookCover are at zero", () => {
    const wrong: string[] = [];
    for (const file of corpusFiles()) {
      const rel = relative(REPO, file).split(sep).join("/");
      const baseline = RATCHET_BASELINE[rel] ?? {};
      for (const [name, count] of Object.entries(ratchetCounts(file))) {
        const allowed = baseline[name] ?? 0;
        if (count > allowed) {
          wrong.push(`${rel}: ${name} ×${count} exceeds baseline ×${allowed}`);
        }
      }
    }
    expect(wrong).toEqual([]);
  });
  it("bans transition-all corpus-wide (#1388, zero since Task 11)", () => {
    const pattern = RATCHET_PATTERNS["transition-all"]!;
    const offenders: string[] = [];
    for (const file of corpusFiles()) {
      pattern.lastIndex = 0;
      if (pattern.test(stringContents(readFileSync(file, "utf8")))) {
        offenders.push(relative(REPO, file).split(sep).join("/"));
      }
    }
    expect(offenders).toEqual([]);
  });
  it("bans variant-prefixed small-step utilities corpus-wide (#1222)", () => {
    const pattern = RATCHET_PATTERNS["prefixed-small-step"]!;
    const offenders: string[] = [];
    for (const file of corpusFiles()) {
      pattern.lastIndex = 0;
      if (pattern.test(stringContents(readFileSync(file, "utf8")))) {
        offenders.push(relative(REPO, file).split(sep).join("/"));
      }
    }
    expect(offenders).toEqual([]);
  });
  it("keeps every baseline entry on a corpus file", () => {
    const corpus = new Set(
      corpusFiles().map((file) => relative(REPO, file).split(sep).join("/")),
    );
    expect(Object.keys(RATCHET_BASELINE).filter((rel) => !corpus.has(rel))).toEqual([]);
  });
});
