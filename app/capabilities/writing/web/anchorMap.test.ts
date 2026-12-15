/**
 * The N-to-editor anchor map (2.4 Task 4, design 6.4; formatting wave 5.8
 * M6): fixtures first, before any UI relies on the map. Markers sit inside
 * and at both edges of the quote -- the failure mode is an off-by-marker
 * decoration -- across scene start/end, multiple blocks, lists, hard
 * breaks and empty paragraphs. Every fixture round-trips: N offsets to
 * editor positions and back land on the quote's own characters.
 */
import { describe, expect, it } from "vitest";

import {
  anchorIndexFromStoredText,
  buildAnchorIndex,
  editorPosToNormalOffset,
  editorSelectionToNormal,
  normalOffsetToEditorPos,
  normalSpanToEditorRange,
  type AnchorIndex,
} from "./anchorMap";
import { sceneDocFromText } from "./sceneDoc";

/** The quote's N span in `index`, located by its plain characters.
 *  N offsets count CODE POINTS (the server's), so the JS string index
 *  converts through the code-point array. */
function quoteSpan(index: AnchorIndex, quote: string): { startN: number; endN: number } {
  const utf16 = index.normalText.indexOf(quote);
  if (utf16 === -1) throw new Error(`quote ${JSON.stringify(quote)} not in ${JSON.stringify(index.normalText)}`);
  const startN = [...index.normalText.slice(0, utf16)].length;
  return { startN, endN: startN + [...quote].length };
}

/** N -> editor -> N must return the quote's own span and characters. */
function expectRoundTrip(index: AnchorIndex, quote: string): { from: number; to: number } {
  const { startN, endN } = quoteSpan(index, quote);
  const range = normalSpanToEditorRange(index, startN, endN);
  if (range === null) throw new Error("span mapped to no editor range");
  expect(range.to).toBeGreaterThan(range.from);
  expect(normalOffsetToEditorPos(index, startN)).toBe(range.from);
  expect(editorPosToNormalOffset(index, range.from)).toBe(startN);
  const back = editorSelectionToNormal(index, range.from, range.to);
  if (back === null) throw new Error("editor range mapped back to nothing");
  expect(back.quote).toBe(quote);
  expect(back.startN).toBe(startN);
  expect(back.endN).toBe(endN);
  return range;
}

describe("the anchor map", () => {
  it("maps a quote at the scene start", () => {
    const index = anchorIndexFromStoredText("Alpha bravo.");
    expect(index.normalText).toBe("Alpha bravo.");
    const range = expectRoundTrip(index, "Alpha");
    // Paragraph open token at 0, content from 1: "Alpha" is positions 1..6.
    expect(range).toEqual({ from: 1, to: 6 });
  });

  it("maps a quote at the scene end", () => {
    const index = anchorIndexFromStoredText("Alpha bravo.");
    const range = expectRoundTrip(index, "bravo.");
    // "Alpha " occupies 1..7, so "bravo." starts at 7 and ends the content.
    expect(range).toEqual({ from: 7, to: 13 });
    expect(normalOffsetToEditorPos(index, index.normalLength)).toBe(13);
  });

  it("carries markers at both edges of the quote without shifting it", () => {
    const plain = anchorIndexFromStoredText("Alpha bravo charlie.");
    const marked = anchorIndexFromStoredText("Alpha *bravo* charlie.");
    const strong = anchorIndexFromStoredText("Alpha **bravo** charlie.");
    expect(marked.normalText).toBe(plain.normalText);
    expect(strong.normalText).toBe(plain.normalText);
    for (const index of [plain, marked, strong]) {
      const range = expectRoundTrip(index, "bravo");
      // Identical editor geometry: markers never enter the editor document.
      expect(range).toEqual({ from: 7, to: 12 });
    }
  });

  it("carries underscore markers, which canonicalize away", () => {
    const index = anchorIndexFromStoredText("_Alpha_ __bravo__ charlie.");
    expect(index.normalText).toBe("Alpha bravo charlie.");
    expectRoundTrip(index, "Alpha");
    expectRoundTrip(index, "bravo");
  });

  it("carries a marker with nothing after it at the scene end", () => {
    const index = anchorIndexFromStoredText("Alpha *bravo*");
    const range = expectRoundTrip(index, "bravo");
    expect(range).toEqual({ from: 7, to: 12 });
  });

  it("carries nested strong and emphasis around the quote (formatting 5.8)", () => {
    const index = anchorIndexFromStoredText('**"Du *wirst* gehorchen."**');
    expect(index.normalText).toBe('"Du wirst gehorchen."');
    expectRoundTrip(index, "wirst");
    const whole = expectRoundTrip(index, '"Du wirst gehorchen."');
    expect(whole).toEqual({ from: 1, to: 1 + '"Du wirst gehorchen."'.length });
  });

  it("carries markers inside the quote", () => {
    const index = anchorIndexFromStoredText("Alpha *bravo charlie* delta.");
    const range = expectRoundTrip(index, "bravo charlie");
    expect(range).toEqual({ from: 7, to: 7 + "bravo charlie".length });
  });

  it("maps a quote in a middle block of several", () => {
    const index = anchorIndexFromStoredText("Alpha one.\n\nBravo two.\n\nCharlie three.");
    expect(index.normalText).toBe("Alpha one.\n\nBravo two.\n\nCharlie three.");
    const range = expectRoundTrip(index, "Bravo two.");
    // Para 1: open 0, content 1..11, close 11; para 2 open 12, content 13..
    expect(range).toEqual({ from: 13, to: 23 });
  });

  it("drops empty paragraphs from both coordinates", () => {
    const index = anchorIndexFromStoredText("\n\nAlpha one.\n\n\n\nBravo two.\n\n");
    expect(index.normalText).toBe("Alpha one.\n\nBravo two.");
    const range = expectRoundTrip(index, "Bravo two.");
    expect(range).toEqual({ from: 13, to: 23 });
  });

  it("carries a hard break inside the quote as one normal character", () => {
    const index = anchorIndexFromStoredText("Alpha bravo\ncharlie delta.");
    expect(index.normalText).toBe("Alpha bravo\ncharlie delta.");
    const range = expectRoundTrip(index, "bravo\ncharlie");
    // "Alpha " 1..7, "bravo" 7..12, the break node at 12, "charlie" 13..20.
    expect(range).toEqual({ from: 7, to: 20 });
  });

  it("maps a quote inside a list item", () => {
    const index = anchorIndexFromStoredText("- Alpha one\n- Bravo two");
    expect(index.normalText).toBe("Alpha one\nBravo two");
    const range = expectRoundTrip(index, "Bravo two");
    // List open 0, item open 1, para open 2, text 3..12, closes 12/13,
    // item 2 open 14, para open 15, text from 16.
    expect(range).toEqual({ from: 16, to: 25 });
    expectRoundTrip(index, "Alpha one");
  });

  it("spans a paragraph separator inside the quote", () => {
    const index = anchorIndexFromStoredText("Alpha one.\n\nBravo two.");
    const range = expectRoundTrip(index, "one.\n\nBravo");
    // "one." starts after "Alpha " (position 7); "Bravo" ends para 2 start.
    expect(range.from).toBe(7);
    expect(range.to).toBe(18);
  });

  it("never inverts a span lying wholly in separator whitespace", () => {
    const index = anchorIndexFromStoredText("Alpha one.\n\nBravo two.");
    const sepStart = index.normalText.indexOf("\n\nBravo");
    const range = normalSpanToEditorRange(index, sepStart, sepStart + 2);
    if (range === null) throw new Error("whitespace span mapped to nothing");
    expect(range.to).toBeGreaterThanOrEqual(range.from);
    expect(range.from).toBe(range.to);
  });

  it("builds the same index from the editor document JSON", () => {
    const stored = "Alpha *bravo* charlie.";
    const fromText = anchorIndexFromStoredText(stored);
    const fromDoc = buildAnchorIndex(sceneDocFromText(stored));
    expect(fromDoc.normalText).toBe(fromText.normalText);
    expect(normalSpanToEditorRange(fromDoc, 6, 11)).toEqual(
      normalSpanToEditorRange(fromText, 6, 11),
    );
  });

  it("answers surrounding context for a selection", () => {
    const index = anchorIndexFromStoredText("Alpha bravo charlie. Delta bravo echo.");
    const { startN, endN } = quoteSpan(index, "bravo");
    const range = normalSpanToEditorRange(index, startN, endN);
    if (range === null) throw new Error("no range");
    const selection = editorSelectionToNormal(index, range.from, range.to);
    if (selection === null) throw new Error("no selection");
    expect(selection.quote).toBe("bravo");
    expect(selection.contextBefore).toBe("Alpha ");
    expect(selection.contextAfter).toBe(" charlie. Delta bravo echo.");
  });

  it("counts code points, not UTF-16 units, around an astral character", () => {
    // Server N is Python code points: "Alpha " (6) + emoji (1) + " " (1)
    // puts "bravo" at 8..13. Editor positions are UTF-16 units: the emoji
    // holds two, so "bravo" stands at 10..15 (para open 0, content from 1).
    const index = anchorIndexFromStoredText("Alpha \u{1F600} bravo charlie.");
    expect(index.normalText).toBe("Alpha \u{1F600} bravo charlie.");
    expect(quoteSpan(index, "bravo")).toEqual({ startN: 8, endN: 13 });
    const range = expectRoundTrip(index, "bravo");
    expect(range).toEqual({ from: 10, to: 15 });
    const withEmoji = expectRoundTrip(index, "\u{1F600} bravo");
    expect(withEmoji).toEqual({ from: 7, to: 15 });
  });

  it("trims a paragraph's trailing hard break in the live index", () => {
    // A live doc JSON the canonicalizer has not seen: break at the end of
    // para 1 and at the start of para 2. Reparse trims both (normalize
    // trimBreaks), so the live N must too -- no phantom "\n" at the edges.
    const index = buildAnchorIndex({
      type: "doc",
      content: [
        {
          type: "paragraph",
          content: [
            { type: "text", text: "Alpha bravo" },
            { type: "hardBreak" },
          ],
        },
        {
          type: "paragraph",
          content: [
            { type: "hardBreak" },
            { type: "text", text: "Charlie delta." },
          ],
        },
      ],
    });
    expect(index.normalText).toBe("Alpha bravo\n\nCharlie delta.");
    // Para 1: open 0, text 1..12, break 12, close 13; para 2: open 14,
    // break 15, text 16..30.
    expect(expectRoundTrip(index, "bravo")).toEqual({ from: 7, to: 12 });
    expect(expectRoundTrip(index, "Charlie delta.")).toEqual({ from: 16, to: 30 });
  });

  it("trims spaces before a hard break in the live index", () => {
    const index = buildAnchorIndex({
      type: "doc",
      content: [
        {
          type: "paragraph",
          content: [
            { type: "text", text: "Alpha bravo  " },
            { type: "hardBreak" },
            { type: "text", text: "charlie delta." },
          ],
        },
      ],
    });
    expect(index.normalText).toBe("Alpha bravo\ncharlie delta.");
    // Text 1..14 (incl. the two trimmed spaces), break 14, "charlie" 15..22.
    expect(expectRoundTrip(index, "bravo\ncharlie")).toEqual({ from: 7, to: 22 });
  });

  it("trims a padded paragraph's edge spaces in the live index", () => {
    // The "  Hello  " shape: a live doc can carry edge padding the parser
    // strips on reparse. N is the trimmed form; editor positions keep
    // the padding's own units (open 0, spaces 1-2, text 3..14, spaces).
    const index = buildAnchorIndex({
      type: "doc",
      content: [
        {
          type: "paragraph",
          content: [{ type: "text", text: "  Hello bravo  " }],
        },
      ],
    });
    expect(index.normalText).toBe("Hello bravo");
    expect(expectRoundTrip(index, "Hello")).toEqual({ from: 3, to: 8 });
    expect(expectRoundTrip(index, "bravo")).toEqual({ from: 9, to: 14 });
  });
});