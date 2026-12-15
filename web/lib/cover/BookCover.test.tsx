// @vitest-environment jsdom
/**
 * The book object as the wizard and the shelf will wear it: a deterministic,
 * presentational cover ported from the Stitch cover-system spec. The contract
 * here is presentation and robustness, not behavior — the model (cover.ts)
 * already pins the mapping, the variant axis and the edges; this file pins
 * what the component does with them.
 *
 * The rulings it obeys: ground/ink ride LITERAL Tailwind utilities (R2 — no dynamic
 * concatenation; the cover's crease, rim, shadow, type and edge radius ride
 * their tokens through literal var() utilities (D11), because Tailwind v4
 * only emits the classes it sees verbatim); the three variants are three real compositions,
 * not one layout with a different attribute (R10, spec Sektion 03); dark mode
 * keeps the pigment and adds only the uniform white-8% rim and the deeper
 * contact shadow (R9, spec Sektion 06). The edges (Sektion 05) must never break
 * the layout: a long title clamps to three lines without an ellipsis and lets
 * the vignette recede, an absent author keeps a localized line, an unknown
 * genre falls to the neutral linen with the atelier seal, and the miniatur
 * keeps only the monogram inside its 36×48 box.
 *
 * The locale is pinned to German (the du-tone catalog) and reset after each
 * test, so the assertions read the words the app actually speaks.
 */
import { act, cleanup, render, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { applyLocale } from "../locale";
import { BookCover } from "./BookCover";
import {
  COVER_SIZES,
  COVER_TEXT_DIMS,
  coverModel,
  variantFor,
  type CoverChannel,
  type CoverSize,
} from "./cover";

/** The spec's own Fall A title: 75 code points, eleven words. */
const LONG_TITLE =
  "Die Chroniken von Svalbard und das verschollene Signal im subglazialen Riss";
/** A single 63-code-point word: shortTitle AND longTitle at once. */
const MAMMOTH_WORD = "Rindfleischetikettierungsüberwachungsaufgabenübertragungsgesetz";

/** Three titles the hash spreads over the three axes, all in one genre. */
const VARIANT_TITLES: Record<0 | 1 | 2, string> = {
  0: "Singularität Eins",
  1: "Villa Blackwood",
  2: "Frequenz Null",
};

/** Three one-word titles the hash spreads over the three axes (Fall D). */
const ONE_WORD_TITLES: Record<0 | 1 | 2, string> = {
  0: "Echo",
  1: "Frost",
  2: "Signal",
};

function root(container: HTMLElement): HTMLElement {
  return container.firstElementChild as HTMLElement;
}

beforeEach(() => {
  applyLocale("de");
});

afterEach(() => {
  cleanup();
  applyLocale("en");
});

describe("BookCover anatomy", () => {
  it("renders the title, the localized genre eyebrow and the author", () => {
    const { container, getByText } = render(
      <BookCover title="Am Flussufer" genre="Literary" author="C. V. H." size="wizard" />,
    );
    expect(root(container).textContent).toContain("Am Flussufer");
    expect(getByText("Literarischer Roman")).toBeTruthy();
    expect(getByText("C. V. H.")).toBeTruthy();
    // Literary rides the legacy sepia ground, via literal utilities (R2).
    expect(root(container).classList.contains("bg-cover-sepia")).toBe(true);
    expect(root(container).classList.contains("text-cover-sepia-ink")).toBe(true);
    // The title reads the shell's one serif token (R17), not a second stack.
    expect(getByText("Am Flussufer").classList.contains("[font-family:var(--font-serif)]")).toBe(
      true,
    );
  });

  it("sizes the root from COVER_SIZES for every canonical view", () => {
    for (const size of Object.keys(COVER_SIZES) as CoverSize[]) {
      const { container, unmount } = render(<BookCover title="Dead Signal" size={size} />);
      expect(root(container).style.width).toBe(`${COVER_SIZES[size].width}px`);
      expect(root(container).style.height).toBe(`${COVER_SIZES[size].height}px`);
      unmount();
    }
  });

  it("wears the asymmetric rounding, the dark rim and the tactile shadow", () => {
    const { container } = render(<BookCover title="Dead Signal" size="wizard" />);
    const cls = root(container).className;
    expect(root(container).classList.contains("rounded-l-none")).toBe(true);
    expect(root(container).classList.contains("rounded-r-[var(--cover-radius-6)]")).toBe(true);
    // The uniform 1px rim on three sides (R9): never the spine side.
    for (const side of ["border-t", "border-r", "border-b"]) {
      expect(root(container).classList.contains(side)).toBe(true);
    }
    expect(root(container).classList.contains("border-l")).toBe(false);
    // white/8 in the dark half, transparent in the light one — the app's
    // color-scheme mechanism, not a media query that a forced theme outruns.
    expect(cls).toContain("[border-color:var(--cover-rim)]");
    // The tactile shadow rides --cover-shadow (D11, standard --shadow-card
    // shape with transparent halves): the token carries both themes'
    // spec geometry as light-dark() colour layers, no literal colours
    // ride the class. The
    // arbitrary-property form is deliberate: a shadow utility with an
    // arbitrary light-dark() value would misread it as a shadow *color*,
    // since light-dark() is a color function.
    expect(cls).toContain("[box-shadow:var(--cover-shadow)]");
    expect(cls).not.toContain("rgba(");
  });

  it("scales the right radius with the book (R13, Sektion 04); the spine stays square", () => {
    const radii: Record<CoverSize, string> = {
      wizard: "rounded-r-[var(--cover-radius-6)]", // spec 701 (D11 token)
      hero: "rounded-r-[var(--cover-radius-5)]", // spec 724 (D11 token)
      shelf: "rounded-r-[var(--cover-radius-4)]", // spec 747 (D11 token)
      mini: "rounded-r-[var(--cover-radius-2)]", // spec 764 (D11 token)
    };
    for (const size of Object.keys(radii) as CoverSize[]) {
      const { container, unmount } = render(<BookCover title="Dead Signal" size={size} />);
      const el = root(container);
      expect(el.classList.contains("rounded-l-none")).toBe(true);
      expect(el.classList.contains(radii[size])).toBe(true);
      // The radius scales with the book, it is not fixed: no other size's
      // radius leaks onto this root.
      for (const [other, radius] of Object.entries(radii)) {
        if (other !== size) expect(el.classList.contains(radius)).toBe(false);
      }
      unmount();
    }
  });

  it("ports the spine crease: pale grounds the pale crease, dark grounds the black", () => {
    const cases: Array<[string, string]> = [
      ["Mystery", "[background-image:var(--cover-crease-pale)]"], // pale ground -> pale crease (D11 token)
      ["Lyrik", "[background-image:var(--cover-crease-pale)]"], // fallback linen -> pale crease (D11 token)
      ["Literary", "[background-image:var(--cover-crease)]"], // sepia -> black crease (D11 token)
      ["Science Fiction", "[background-image:var(--cover-crease)]"], // ink -> black crease (D11 token)
    ];
    for (const [genre, marker] of cases) {
      const { container, unmount } = render(
        <BookCover title="Dead Signal" genre={genre} size="wizard" />,
      );
      const crease = root(container).querySelector(".inset-y-0");
      expect(crease).not.toBeNull();
      expect(crease?.className).toContain(marker);
      expect(crease?.classList.contains("w-3")).toBe(true); // wizard, spec Sektion 04
      unmount();
    }
  });

  it("keeps the blind-deboss boundary on full sizes and culls it at mini", () => {
    const full = render(<BookCover title="Dead Signal" size="wizard" />);
    const deboss = root(full.container).querySelector(".inset-\\[6px\\]");
    expect(deboss).not.toBeNull();
    expect(deboss?.classList.contains("rounded-r-[var(--cover-radius-4)]")).toBe(true);
    // The drafted gold rides the cover's own token (--cover-deboss in
    // globals.css), not the raw Tailwind palette; the opacity stays drafted.
    expect(deboss?.classList.contains("border-cover-deboss/20")).toBe(true);
    full.unmount();

    const mini = render(<BookCover title="Dead Signal" size="mini" />);
    expect(root(mini.container).querySelector(".inset-\\[6px\\]")).toBeNull();
  });
});

describe("BookCover per-size matrix (Sektion 04)", () => {
  it("sets the eyebrow type per size (R14): wizard 9px, hero 8px, shelf 7px", () => {
    const types: Record<"wizard" | "hero" | "shelf", [string, string]> = {
      wizard: ["[font-size:var(--cover-font-9)]", "tracking-widest"], // spec 704 (D11 token)
      hero: ["[font-size:var(--cover-font-8)]", "tracking-widest"], // spec 727 (D11 token)
      shelf: ["[font-size:var(--cover-font-7)]", "tracking-wider"], // spec 750 (D11 token)
    };
    for (const size of Object.keys(types) as Array<"wizard" | "hero" | "shelf">) {
      const { container, unmount } = render(
        <BookCover title="Dead Signal" genre="Historical" size={size} />,
      );
      const eyebrow = within(container).getByText("Historischer Roman");
      expect(eyebrow.classList.contains(types[size][0])).toBe(true);
      expect(eyebrow.classList.contains(types[size][1])).toBe(true);
      // No other size's font size leaks onto this eyebrow.
      for (const [other, [fontSize]] of Object.entries(types)) {
        if (other !== size) expect(eyebrow.classList.contains(fontSize)).toBe(false);
      }
      // Nor does a foreign tracking (R20): wizard and hero share
      // tracking-widest per the matrix, so exclusivity runs over the distinct
      // tracking values — a leaked one from the other group still fails.
      const trackings = new Set(Object.values(types).map(([, tracking]) => tracking));
      for (const tracking of trackings) {
        if (tracking !== types[size][1]) expect(eyebrow.classList.contains(tracking)).toBe(false);
      }
      // The anatomy specimen's old 10px/0.2em baseline is not the matrix.
      expect(eyebrow.classList.contains("text-[10px]")).toBe(false);
      expect(eyebrow.classList.contains("tracking-[0.2em]")).toBe(false);
      unmount();
    }
  });

  it("sets the normal title's leading per size: shelf snug, wizard and hero tight", () => {
    const leadings: Record<"wizard" | "hero" | "shelf", [string, string]> = {
      wizard: ["leading-tight", "max-h-[3.75em]"], // spec 713
      hero: ["leading-tight", "max-h-[3.75em]"], // spec 736
      shelf: ["leading-snug", "max-h-[4.125em]"], // spec 753
    };
    for (const size of Object.keys(leadings) as Array<"wizard" | "hero" | "shelf">) {
      const { container, unmount } = render(<BookCover title="Dead Signal" size={size} />);
      const title = within(container).getByText("Dead Signal");
      expect(title.classList.contains(leadings[size][0])).toBe(true);
      // The three-line clamp tracks the leading (3 × the line-height).
      expect(title.classList.contains(leadings[size][1])).toBe(true);
      const other = leadings[size][0] === "leading-tight" ? "leading-snug" : "leading-tight";
      expect(title.classList.contains(other)).toBe(false);
      unmount();
    }
  });

  it("spaces the title block per size: wizard space-y-1, hero and shelf space-y-0.5", () => {
    const spacing: Record<"wizard" | "hero" | "shelf", string> = {
      wizard: "space-y-1", // spec 712
      hero: "space-y-0.5", // spec 735
      shelf: "space-y-0.5", // spec 752
    };
    for (const size of Object.keys(spacing) as Array<"wizard" | "hero" | "shelf">) {
      // Variants 0 and 1 both carry a title+author block; the hash is
      // size-independent, so these two titles hit both at every size.
      for (const variant of [0, 1] as const) {
        const title = VARIANT_TITLES[variant];
        const { container, unmount } = render(
          <BookCover title={title} genre="Science Fiction" size={size} />,
        );
        const block = within(container).getByText(title).parentElement;
        expect(block?.classList.contains(spacing[size])).toBe(true);
        const other = spacing[size] === "space-y-1" ? "space-y-0.5" : "space-y-1";
        expect(block?.classList.contains(other)).toBe(false);
        unmount();
      }
    }
  });

  it("scales the spine crease with the book (R12); no other size's width leaks", () => {
    const widths: Record<CoverSize, string> = {
      wizard: "w-3", // spec 702
      hero: "w-2.5", // spec 725
      shelf: "w-2", // spec 748
      mini: "w-1", // spec 765
    };
    for (const size of Object.keys(widths) as CoverSize[]) {
      const { container, unmount } = render(<BookCover title="Dead Signal" size={size} />);
      const crease = root(container).querySelector(".inset-y-0");
      expect(crease).not.toBeNull();
      expect(crease?.classList.contains(widths[size])).toBe(true);
      for (const [other, width] of Object.entries(widths)) {
        if (other !== size) expect(crease?.classList.contains(width)).toBe(false);
      }
      unmount();
    }
  });
});

describe("BookCover ground and ink (R2)", () => {
  it("applies a literal bg-cover-* / text-cover-*-ink pair for every channel", () => {
    const pairs: Array<[CoverChannel, string, string, string]> = [
      ["scifi", "Science Fiction", "bg-cover-ink", "text-cover-ink-ink"],
      ["fantasy", "Fantasy", "bg-cover-fantasy", "text-cover-fantasy-ink"],
      ["mystery", "Mystery", "bg-cover-pale", "text-cover-pale-ink"],
      ["literary", "Literary", "bg-cover-sepia", "text-cover-sepia-ink"],
      ["historical", "Historical", "bg-cover-slate", "text-cover-slate-ink"],
      ["romance", "Romance", "bg-cover-romance", "text-cover-romance-ink"],
      ["thriller", "Thriller", "bg-cover-thriller", "text-cover-thriller-ink"],
      ["fallback", "Lyrik", "bg-cover-fallback", "text-cover-fallback-ink"],
    ];
    for (const [channel, genre, ground, ink] of pairs) {
      const { container, unmount } = render(
        <BookCover title="Dead Signal" genre={genre} size="wizard" />,
      );
      const el = root(container);
      expect(el.getAttribute("data-channel")).toBe(channel);
      expect(el.classList.contains(ground)).toBe(true);
      expect(el.classList.contains(ink)).toBe(true);
      // No dynamic pigment: the scanner must see the class, not a var().
      expect(el.className).not.toContain("bg-[var(");
      expect(el.className).not.toContain("text-[var(");
      unmount();
    }
  });

  it("pins the literal palette to the model's groundToken/inkToken for all eight channels", () => {
    const genres: Record<CoverChannel, string> = {
      scifi: "Science Fiction",
      fantasy: "Fantasy",
      mystery: "Mystery",
      literary: "Literary",
      historical: "Historical",
      romance: "Romance",
      thriller: "Thriller",
      fallback: "Lyrik",
    };
    for (const channel of Object.keys(genres) as CoverChannel[]) {
      const genre = genres[channel];
      const model = coverModel({ title: "Dead Signal", genre, size: "wizard" });
      expect(model.channel).toBe(channel);
      const { container, unmount } = render(
        <BookCover title="Dead Signal" genre={genre} size="wizard" />,
      );
      const el = root(container);
      // The expected classes are computed from the model's tokens here in
      // the test; the component itself keeps literals (R2). Exactly one
      // ground and one ink class, and they are the model's — so the static
      // PALETTE cannot silently drift from CHANNEL_TOKENS.
      const grounds = Array.from(el.classList).filter((cls) => cls.startsWith("bg-cover-"));
      const inks = Array.from(el.classList).filter((cls) => cls.startsWith("text-cover-"));
      expect(grounds).toEqual([`bg-${model.groundToken}`]);
      expect(inks).toEqual([`text-${model.inkToken}`]);
      unmount();
    }
  });
});

describe("BookCover dimmed text (R15)", () => {
  it("pins the literal opacity utilities to the model's per-channel dims", () => {
    const genres: Record<CoverChannel, string> = {
      scifi: "Science Fiction",
      fantasy: "Fantasy",
      mystery: "Mystery",
      literary: "Literary",
      historical: "Historical",
      romance: "Romance",
      thriller: "Thriller",
      fallback: "Lyrik",
    };
    const opacityClasses = (el: Element) =>
      Array.from(el.classList).filter((cls) => cls.startsWith("opacity-"));
    // The expected utility is computed from the model's numeric dim here in
    // the test; the component itself keeps literals (R2). Exactly one opacity
    // class per role, and it is the model's — so TEXT_OPACITY cannot silently
    // drift from COVER_TEXT_DIMS, and no arbitrary opacity utility can slip in.
    const utility = (dim: number) => `opacity-${Math.round(dim * 100)}`;
    for (const channel of Object.keys(genres) as CoverChannel[]) {
      const dims = COVER_TEXT_DIMS[channel];
      for (const size of ["wizard", "hero", "shelf"] as const) {
        // Variant 0 carries the author as a span beside the title.
        const full = render(
          <BookCover
            title={VARIANT_TITLES[0]}
            genre={genres[channel]}
            author="K. V. Holm"
            size={size}
          />,
        );
        const eyebrow = full.container.querySelector(".uppercase");
        expect(eyebrow).not.toBeNull();
        expect(opacityClasses(eyebrow as Element)).toEqual([utility(dims.eyebrow)]);
        expect(opacityClasses(full.getByText("K. V. Holm"))).toEqual([utility(dims.author[size])]);
        full.unmount();

        // Variant 2 carries the author as the rule-bound foot line instead.
        const monumental = render(
          <BookCover
            title={VARIANT_TITLES[2]}
            genre={genres[channel]}
            author="K. V. Holm"
            size={size}
          />,
        );
        expect(opacityClasses(monumental.getByText("K. V. Holm"))).toEqual([utility(dims.foot)]);
        monumental.unmount();
      }
    }
  });
});

describe("BookCover size tiers", () => {
  it("mini keeps only the monogram inside the 36×48 box", () => {
    const { container, getByText, queryByText } = render(
      <BookCover title="Dead Signal" genre="Science Fiction" author="K. V. Holm" size="mini" />,
    );
    const monogram = getByText("DS");
    // The miniature's monogram is bold (spec 767), not semibold.
    expect(monogram.classList.contains("font-bold")).toBe(true);
    expect(monogram.classList.contains("font-semibold")).toBe(false);
    expect(queryByText("Dead Signal")).toBeNull();
    expect(queryByText("K. V. Holm")).toBeNull();
    expect(queryByText("Science Fiction")).toBeNull();
    expect(container.querySelector("svg[data-channel]")).toBeNull();
    expect(root(container).style.width).toBe("36px");
    expect(root(container).style.height).toBe("48px");
  });

  it("falls back to N for an empty title's monogram", () => {
    const { getByText } = render(<BookCover title="   " size="mini" />);
    expect(getByText("N")).toBeTruthy();
  });

  it("shows the eyebrow and author exactly when the model's tier flags say so", () => {
    for (const size of Object.keys(COVER_SIZES) as CoverSize[]) {
      const props = { title: "Dead Signal", genre: "Science Fiction", author: "K. V. Holm" };
      const model = coverModel({ ...props, size });
      const { container, unmount } = render(<BookCover {...props} size={size} />);
      const view = within(container);
      expect(view.queryByText("Science Fiction") !== null).toBe(model.showEyebrow);
      expect(view.queryByText("K. V. Holm") !== null).toBe(model.showAuthor);
      unmount();
    }
  });

  it("wizard and hero keep the vignette; shelf culls it", () => {
    const shelf = render(<BookCover title="Dead Signal" genre="Science Fiction" size="shelf" />);
    expect(
      coverModel({ title: "Dead Signal", genre: "Science Fiction", size: "shelf" }).showVignette,
    ).toBe(false);
    expect(shelf.container.querySelector("svg[data-channel]")).toBeNull();
    shelf.unmount();

    const hero = render(<BookCover title="Dead Signal" genre="Science Fiction" size="hero" />);
    expect(
      coverModel({ title: "Dead Signal", genre: "Science Fiction", size: "hero" }).showVignette,
    ).toBe(true);
    expect(hero.container.querySelector('svg[data-channel="scifi"]')).not.toBeNull();
    hero.unmount();

    const wizard = render(<BookCover title="Dead Signal" genre="Science Fiction" size="wizard" />);
    expect(wizard.container.querySelector('svg[data-channel="scifi"]')).not.toBeNull();
  });
});

describe("BookCover edges (spec Sektion 05)", () => {
  it("clamps a long title to three lines without an ellipsis; the vignette recedes", () => {
    const { container, getByText } = render(
      <BookCover title={LONG_TITLE} genre="Thriller" author="Prof. L. Nansen" size="wizard" />,
    );
    const title = getByText(LONG_TITLE);
    expect(title.classList.contains("overflow-hidden")).toBe(true);
    expect(title.classList.contains("max-h-[4.125em]")).toBe(true);
    expect(title.classList.contains("leading-snug")).toBe(true);
    expect(title.textContent).not.toContain("…");
    expect(root(container).textContent).not.toContain("…");
    // The vector steps back when the title runs long.
    expect(container.querySelector("svg[data-channel]")).toBeNull();
  });

  it("survives a single mammoth word: clamped, broken, never overflowing", () => {
    const { container, getByText } = render(
      <BookCover title={MAMMOTH_WORD} genre="Fantasy" size="wizard" />,
    );
    const title = getByText(MAMMOTH_WORD);
    expect(title.classList.contains("overflow-hidden")).toBe(true);
    expect(title.classList.contains("break-words")).toBe(true);
    expect(title.classList.contains("max-h-[4.125em]")).toBe(true);
    expect(title.textContent).not.toContain("…");
    expect(container.querySelector("svg[data-channel]")).toBeNull();
  });

  it("gives a one-word title the larger monumental scale", () => {
    const short = render(<BookCover title="Echo" genre="Fantasy" size="wizard" />);
    const shortTitle = short.getByText("Echo");
    expect(shortTitle.classList.contains("[font-size:var(--cover-font-28)]")).toBe(true);
    expect(shortTitle.classList.contains("leading-none")).toBe(true);
    expect(shortTitle.classList.contains("tracking-wide")).toBe(true);
    short.unmount();

    const normal = render(<BookCover title="Dead Signal" genre="Fantasy" size="wizard" />);
    expect(normal.getByText("Dead Signal").classList.contains("[font-size:var(--cover-font-21)]")).toBe(true);
  });

  it("shows the localized Anonymus for a null, empty or whitespace author", () => {
    for (const author of [null, "", "   "]) {
      const { getByText, unmount } = render(
        <BookCover title="Fragment III" genre="Literary" author={author} size="wizard" />,
      );
      expect(getByText("Anonymus")).toBeTruthy();
      unmount();
    }
  });

  it("falls back to the neutral linen and the atelier seal for an unknown genre", () => {
    for (const genre of ["Lyrik", null, "", "Essayistik", "unknown"]) {
      const { container, unmount } = render(
        <BookCover title="Unbenannter Entwurf" genre={genre} size="wizard" />,
      );
      const el = root(container);
      expect(el.getAttribute("data-channel")).toBe("fallback");
      expect(el.classList.contains("bg-cover-fallback")).toBe(true);
      expect(container.querySelector('svg[data-channel="fallback"]')).not.toBeNull();
      unmount();
    }
  });
});

describe("BookCover one-word hairline (Fall D, spec 864)", () => {
  /** The hairline's literal utilities (R2) — the rule() grammar's current/40,
   * so it reads on light and dark grounds alike. */
  const HAIRLINE = ["w-6", "h-[1px]", "bg-current/40", "mt-3"];

  const hairlines = (container: HTMLElement) =>
    Array.from(container.querySelectorAll("div")).filter(
      (el) => el.classList.contains("w-6") && el.classList.contains("h-[1px]"),
    );

  it("draws the hairline directly under a one-word title, in every composition and full size", () => {
    for (const variant of [0, 1, 2] as const) {
      const title = ONE_WORD_TITLES[variant];
      for (const size of ["wizard", "hero", "shelf"] as const) {
        // The model decides the axis and the short-title flag; the test
        // follows it rather than hardcoding a variant it cannot control.
        const model = coverModel({ title, size });
        expect(model.shortTitle).toBe(true);
        expect(model.variant).toBe(variant);
        const { container, unmount } = render(
          <BookCover title={title} genre="Fantasy" size={size} />,
        );
        const titleEl = within(container).getByText(title);
        const hairline = titleEl.nextElementSibling;
        expect(hairline).not.toBeNull();
        expect(hairline?.getAttribute("aria-hidden")).toBe("true");
        // Exactly the spec's utilities; centered only in the classic
        // composition, the rule(centered) grammar.
        expect(Array.from(hairline?.classList ?? [])).toEqual(
          variant === 0 ? [...HAIRLINE, "mx-auto"] : HAIRLINE,
        );
        // Directly after the title, inside the title's own block.
        expect(hairline?.parentElement).toBe(titleEl.parentElement);
        unmount();
      }
    }
  });

  it("draws the hairline for the mammoth word too: shortTitle wins the flag collision", () => {
    // The one title where the two flags collide (63 code points, one word):
    // the settled rule is "whenever model.shortTitle", so the hairline stays
    // even though longTitle is also true. Pins the boundary against a future
    // shortTitle && !longTitle narrowing that would drop it silently.
    for (const size of ["wizard", "hero", "shelf"] as const) {
      const model = coverModel({ title: MAMMOTH_WORD, size });
      expect(model.shortTitle).toBe(true);
      expect(model.longTitle).toBe(true);
      const { container, unmount } = render(
        <BookCover title={MAMMOTH_WORD} genre="Fantasy" size={size} />,
      );
      const titleEl = within(container).getByText(MAMMOTH_WORD);
      const hairline = titleEl.nextElementSibling;
      expect(hairline).not.toBeNull();
      expect(hairline?.getAttribute("aria-hidden")).toBe("true");
      // Same assertion shape as the positive test above; the alignment
      // follows the model's variant, which the hash decides for this word.
      expect(Array.from(hairline?.classList ?? [])).toEqual(
        model.variant === 0 ? [...HAIRLINE, "mx-auto"] : HAIRLINE,
      );
      // Directly after the title, inside the title's own block.
      expect(hairline?.parentElement).toBe(titleEl.parentElement);
      unmount();
    }
  });

  it("keeps multi-word and long titles without the hairline", () => {
    for (const title of [...Object.values(VARIANT_TITLES), LONG_TITLE]) {
      for (const size of ["wizard", "hero", "shelf"] as const) {
        const { container, unmount } = render(
          <BookCover title={title} genre="Fantasy" size={size} />,
        );
        expect(coverModel({ title, size }).shortTitle).toBe(false);
        expect(hairlines(container)).toEqual([]);
        unmount();
      }
    }
  });

  it("gives the miniature no hairline — it renders no title", () => {
    for (const variant of [0, 1, 2] as const) {
      const { container, unmount } = render(
        <BookCover title={ONE_WORD_TITLES[variant]} size="mini" />,
      );
      expect(hairlines(container)).toEqual([]);
      unmount();
    }
  });
});

describe("BookCover variant axis (R10, spec Sektion 03)", () => {
  it("is deterministic: the same props carry the same data-variant in {0,1,2}", () => {
    const a = render(<BookCover title="Dead Signal" genre="Science Fiction" size="wizard" />);
    const b = render(<BookCover title="Dead Signal" genre="Science Fiction" size="wizard" />);
    const va = root(a.container).getAttribute("data-variant");
    const vb = root(b.container).getAttribute("data-variant");
    expect(va).toBe(vb);
    expect(["0", "1", "2"]).toContain(va);
    expect(va).toBe(String(variantFor("Dead Signal")));
  });

  it("does not force two same-genre titles onto one axis", () => {
    const a = render(<BookCover title={VARIANT_TITLES[0]} genre="Science Fiction" size="wizard" />);
    const b = render(<BookCover title={VARIANT_TITLES[1]} genre="Science Fiction" size="wizard" />);
    expect(root(a.container).getAttribute("data-variant")).not.toBe(
      root(b.container).getAttribute("data-variant"),
    );
  });

  it("builds three structurally distinct compositions, not one layout relabeled", () => {
    const views = ([0, 1, 2] as const).map((variant) => {
      const view = render(
        <BookCover title={VARIANT_TITLES[variant]} genre="Science Fiction" size="wizard" />,
      );
      const el = root(view.container);
      expect(el.getAttribute("data-variant")).toBe(String(variant));
      return { variant, el, view };
    });

    const [v0, v1, v2] = views;
    expect(v0).toBeDefined();
    expect(v1).toBeDefined();
    expect(v2).toBeDefined();

    // 0 — centered classic: the title block centers, the vignette rests in the
    // optical middle on a centered band.
    const title0 = within(v0!.el).getByText(VARIANT_TITLES[0]);
    expect(title0.parentElement?.classList.contains("text-center")).toBe(true);
    const svg0 = v0!.el.querySelector("svg[data-channel]");
    expect(svg0?.parentElement?.classList.contains("justify-center")).toBe(true);

    // 1 — offset axis: the vignette shifts off the spine on a pl-8 band, the
    // title block stays left-aligned (no centering).
    const title1 = within(v1!.el).getByText(VARIANT_TITLES[1]);
    expect(title1.parentElement?.classList.contains("text-center")).toBe(false);
    const svg1 = v1!.el.querySelector("svg[data-channel]");
    expect(svg1?.parentElement?.classList.contains("pl-8")).toBe(true);

    // 2 — monumental whitespace: the vignette is a small edge mark beside the
    // eyebrow in the top row, the title owns a my-auto band, the author sits
    // under a rule at the foot.
    const title2 = within(v2!.el).getByText(VARIANT_TITLES[2]);
    expect(title2.parentElement?.classList.contains("my-auto")).toBe(true);
    const svg2 = v2!.el.querySelector("svg[data-channel]");
    const topRow = svg2?.parentElement;
    expect(topRow?.classList.contains("justify-between")).toBe(true);
    expect(topRow?.textContent).toContain("Science Fiction");
    const author2 = within(v2!.el).getByText("Anonymus");
    expect(author2.classList.contains("border-t")).toBe(true);

    // The three compositions are pairwise different markup even with the
    // title text AND the data-variant attribute masked out — the difference
    // is the layout itself, not the words and not the label.
    const shape = (el: HTMLElement) =>
      el.innerHTML.replace(/data-variant="\d"/g, "").replace(/>[^<]+</g, "><");
    const shapes = new Set(views.map(({ el }) => shape(el)));
    expect(shapes.size).toBe(3);

    for (const { view } of views) view.unmount();
  });
});

describe("BookCover i18n", () => {
  it("speaks the active locale and re-renders when it changes", () => {
    const { getByText, queryByText } = render(
      <BookCover title="Fragment III" genre="Literary" author={null} size="wizard" />,
    );
    expect(getByText("Literarischer Roman")).toBeTruthy();
    expect(getByText("Anonymus")).toBeTruthy();

    act(() => {
      applyLocale("en");
    });
    expect(queryByText("Literarischer Roman")).toBeNull();
    expect(getByText("Literary Fiction")).toBeTruthy();
    expect(getByText("Anonymous")).toBeTruthy();

    act(() => {
      applyLocale("fr");
    });
    expect(getByText("Roman littéraire")).toBeTruthy();
    expect(getByText("Anonyme")).toBeTruthy();
  });
});
