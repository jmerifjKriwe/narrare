/**
 * The N-to-editor anchor map (2.4 Task 4, design 6.4; formatting wave 5.8
 * M6): the pure conversion between normal-form offsets -- where comment
 * anchors are resolved and stored (the server's `project_text` plain
 * projection) -- and ProseMirror editor positions -- where decorations
 * are drawn and jump-to-passage seats the caret.
 *
 * Two counters, kept apart on purpose: N positions count CODE POINTS
 * (the server's Python indexing), editor positions count UTF-16 units
 * (ProseMirror's). An astral character is one N character holding two
 * editor positions; the index carries both (`normalChars` +
 * `editorPosOfChar`/`editorLengthOfChar`) and every conversion
 * translates between them, so a server offset never lands mid-surrogate
 * or on the wrong word.
 *
 * The map mirrors the plain projection exactly (web/lib/content/project):
 * blocks join with "\n\n", list items with "\n", hard breaks stay as one
 * "\n", markers vanish (they never enter the editor document), blocks
 * whose text trims to nothing drop out of both coordinates, and a
 * thematic break projects to nothing. It also mirrors the normalizer's
 * edge trims (normalize.ts `trimBreaks`/`cleanInlines` plus the parser's
 * paragraph-edge padding): per textblock, leading/trailing hard breaks
 * and edge spaces/tabs drop out of N -- editor positions still occupy
 * their units, only N loses them -- and spaces/tabs immediately before
 * a hard break drop out too. A live (not yet saved) document therefore
 * indexes exactly as its reparsed canonical text will on the server,
 * with no reload in between.
 *
 * Edges follow 5.8: a normal position in trimmed whitespace has no
 * editor position of its own -- a span start there maps to the next
 * content character, a span end to the end of the previous one, and a
 * span lying wholly in that whitespace is empty at the start edge,
 * never inverted. The inverse conversions snap the same way, so a
 * selection's characters round-trip exactly.
 */
import type { JSONContent } from "@tiptap/core";

import { sceneDocFromText } from "./sceneDoc";

/** How much plain context either side of a selection travels with a
 *  comment create -- disambiguation input for the server's resolver,
 *  never stored truth (the server cuts its own 32 characters). */
export const SELECTION_CONTEXT_CHARACTERS = 64;

/** One editor document flattened into the two coordinates. */
export interface AnchorIndex {
  /** The normal form: the plain projection, markers gone. */
  normalText: string;
  /** The normal form as code points, one entry per N character --
   *  the array every offset names. */
  normalChars: string[];
  /** How many N characters stand (code points, the server's count). */
  normalLength: number;
  /** Per normal character, its editor position: a text character's own
   *  position, a hard break's node position, or null for a block
   *  separator (the "\n\n" / list "\n" the editor trims away). */
  editorPosOfChar: (number | null)[];
  /** Per normal character, how many editor (UTF-16) units it holds:
   *  2 for an astral character, 1 otherwise. */
  editorLengthOfChar: number[];
  /** Per normal character, whether it is decoratable text (versus a
   *  hard break or a separator). */
  isTextChar: boolean[];
  /** The document's ProseMirror size (positions run 0..size). */
  documentSize: number;
}

interface Flattened {
  text: string;
  chars: string[];
  editorPos: (number | null)[];
  editorLen: number[];
  isText: boolean[];
  size: number;
}

/** One flattened inline entry before trims: a code point (`ch` may hold
 *  two UTF-16 units) at its editor position, or a hard break. */
interface RawChar {
  ch: string;
  editorPos: number;
  editorLen: number;
  isText: boolean;
}

function flattenInlines(content: JSONContent[] | undefined, contentStart: number): Flattened {
  const raw: RawChar[] = [];
  let cursor = contentStart;
  for (const node of content ?? []) {
    if (node.type === "text") {
      const value = node.text ?? "";
      // Code points, not UTF-16 units: one N character per scalar, while
      // the editor cursor advances by the character's UTF-16 length.
      for (const ch of value) {
        raw.push({ ch, editorPos: cursor, editorLen: ch.length, isText: true });
        cursor += ch.length;
      }
    } else if (node.type === "hardBreak") {
      raw.push({ ch: "\n", editorPos: cursor, editorLen: 1, isText: false });
      cursor += 1;
    }
    // Other inline nodes carry no scene-profile content.
  }
  // The normalizer's trims, mirrored on the flattened sequence (marks
  // are attributes on editor text nodes, so sequence edges are block
  // edges): spaces/tabs before a hard break drop out (`cleanInlines`),
  // then leading/trailing breaks and edge padding drop out
  // (`trimBreaks` plus the parser's edge trim). Editor units are NOT
  // given back -- `size` below still counts every cursor position.
  const isSpaceTab = (entry: RawChar): boolean =>
    entry.isText && (entry.ch === " " || entry.ch === "\t");
  const isBreak = (entry: RawChar): boolean => !entry.isText;
  const kept: RawChar[] = [];
  for (const entry of raw) {
    if (isBreak(entry)) {
      while (kept.length > 0) {
        const last = kept[kept.length - 1];
        if (last === undefined || !isSpaceTab(last)) break;
        kept.pop();
      }
    }
    kept.push(entry);
  }
  let start = 0;
  let end = kept.length;
  while (start < end) {
    const first = kept[start];
    if (first === undefined || (!isBreak(first) && !isSpaceTab(first))) break;
    start += 1;
  }
  while (end > start) {
    const last = kept[end - 1];
    if (last === undefined || (!isBreak(last) && !isSpaceTab(last))) break;
    end -= 1;
  }
  const entries = kept.slice(start, end);
  return {
    text: entries.map((entry) => entry.ch).join(""),
    chars: entries.map((entry) => entry.ch),
    editorPos: entries.map((entry) => entry.editorPos),
    editorLen: entries.map((entry) => entry.editorLen),
    isText: entries.map((entry) => entry.isText),
    size: cursor - contentStart,
  };
}

/** Join kept blocks with `separator`, one trimmed character joining the
 *  two sides (the projection's own join, mirrored). */
function joinFlattened(parts: Flattened[], separator: string): Flattened {
  const kept = parts.filter((part) => part.text.trim() !== "");
  const chars: string[] = [];
  const editorPos: (number | null)[] = [];
  const editorLen: number[] = [];
  const isText: boolean[] = [];
  kept.forEach((part, index) => {
    if (index > 0) {
      for (const ch of separator) {
        chars.push(ch);
        editorPos.push(null);
        editorLen.push(1);
        isText.push(false);
      }
    }
    chars.push(...part.chars);
    editorPos.push(...part.editorPos);
    editorLen.push(...part.editorLen);
    isText.push(...part.isText);
  });
  return {
    text: chars.join(""),
    chars,
    editorPos,
    editorLen,
    isText,
    size: parts.reduce((sum, part) => sum + part.size, 0),
  };
}

function flattenBlockList(
  blocks: JSONContent[] | undefined,
  startPos: number,
): Flattened {
  const parts: Flattened[] = [];
  let cursor = startPos;
  for (const block of blocks ?? []) {
    const flat = flattenBlock(block, cursor);
    parts.push(flat);
    cursor += flat.size;
  }
  const joined = joinFlattened(parts, "\n\n");
  return { ...joined, size: cursor - startPos };
}

function flattenBlock(node: JSONContent, startPos: number): Flattened {
  if (node.type === "paragraph" || node.type === "heading") {
    const inner = flattenInlines(node.content, startPos + 1);
    return { ...inner, size: inner.size + 2 };
  }
  if (node.type === "horizontalRule") {
    return { text: "", chars: [], editorPos: [], editorLen: [], isText: [], size: 1 };
  }
  if (node.type === "bulletList" || node.type === "orderedList") {
    const items: Flattened[] = [];
    let cursor = startPos + 1;
    for (const item of node.content ?? []) {
      const flat = flattenBlockList(item.content, cursor + 1);
      const itemFlat: Flattened = { ...flat, size: flat.size + 2 };
      items.push(itemFlat);
      cursor += itemFlat.size;
    }
    // The projection joins every item (even an empty one) with "\n";
    // the kept-filter at the parent decides whether the list stands.
    const chars: string[] = [];
    const editorPos: (number | null)[] = [];
    const editorLen: number[] = [];
    const isText: boolean[] = [];
    items.forEach((item, index) => {
      if (index > 0) {
        chars.push("\n");
        editorPos.push(null);
        editorLen.push(1);
        isText.push(false);
      }
      chars.push(...item.chars);
      editorPos.push(...item.editorPos);
      editorLen.push(...item.editorLen);
      isText.push(...item.isText);
    });
    return {
      text: chars.join(""),
      chars,
      editorPos,
      editorLen,
      isText,
      size: cursor - startPos + 1,
    };
  }
  // A construct the scene schema cannot carry: no text, no size the
  // document would not also skip -- the editor bridge drops it too.
  return { text: "", chars: [], editorPos: [], editorLen: [], isText: [], size: 0 };
}

/** Index one editor document (its JSON form, as `sceneDocFromText` or
 *  `editor.getJSON()` produces). */
export function buildAnchorIndex(doc: JSONContent): AnchorIndex {
  const flat = flattenBlockList(doc.content, 0);
  return {
    normalText: flat.text,
    normalChars: flat.chars,
    normalLength: flat.chars.length,
    editorPosOfChar: flat.editorPos,
    editorLengthOfChar: flat.editorLen,
    isTextChar: flat.isText,
    documentSize: flat.size,
  };
}

/** Index a stored canonical body through the editor bridge -- the
 *  saved text's own geometry, for tests and read-side faces. */
export function anchorIndexFromStoredText(stored: string): AnchorIndex {
  return buildAnchorIndex(sceneDocFromText(stored));
}

/** The editor position a normal offset starts at: the offset's own
 *  character when it is text, else the next text character (a span
 *  start in trimmed whitespace lands on the following content), else
 *  the end of the last text character. Null when no text stands. */
export function normalOffsetToEditorPos(index: AnchorIndex, offset: number): number | null {
  const clamped = Math.max(0, Math.min(offset, index.normalLength));
  for (let at = clamped; at < index.normalLength; at += 1) {
    const pos = index.editorPosOfChar[at];
    if (index.isTextChar[at] && pos != null) return pos;
  }
  for (let at = clamped - 1; at >= 0; at -= 1) {
    const pos = index.editorPosOfChar[at];
    if (index.isTextChar[at] && pos != null) return pos + (index.editorLengthOfChar[at] ?? 1);
  }
  return null;
}

/** The editor position a normal offset ends at: just past the last
 *  text character before it (a span end in trimmed whitespace lands on
 *  the previous content's end), else the first text character. */
export function normalOffsetToEditorEnd(index: AnchorIndex, offset: number): number | null {
  const clamped = Math.max(0, Math.min(offset, index.normalLength));
  for (let at = clamped - 1; at >= 0; at -= 1) {
    const pos = index.editorPosOfChar[at];
    if (index.isTextChar[at] && pos != null) return pos + (index.editorLengthOfChar[at] ?? 1);
  }
  return normalOffsetToEditorPos(index, clamped);
}

/** A normal span as an editor range, edges snapped per 5.8 and never
 *  inverted: a span wholly in separator whitespace is empty at its
 *  start edge. Null only when the document carries no text at all. */
export function normalSpanToEditorRange(
  index: AnchorIndex,
  startN: number,
  endN: number,
): { from: number; to: number } | null {
  const start = Math.min(startN, endN);
  const end = Math.max(startN, endN);
  const from = normalOffsetToEditorPos(index, start);
  const to = normalOffsetToEditorEnd(index, end);
  if (from === null && to === null) return null;
  if (from === null || to === null) {
    const edge = from ?? to ?? 0;
    return { from: edge, to: edge };
  }
  if (to < from) return { from, to: from };
  return { from, to };
}

/** The normal offset (code points) an editor position names: a text
 *  character's own start, else just past the character it closes, else
 *  a hard break's character, else the next text character's offset
 *  (block-token positions snap forward to the following content). */
export function editorPosToNormalOffset(index: AnchorIndex, pos: number): number | null {
  for (let at = 0; at < index.normalLength; at += 1) {
    if (index.isTextChar[at] && index.editorPosOfChar[at] === pos) return at;
  }
  for (let at = 0; at < index.normalLength; at += 1) {
    const charPos = index.editorPosOfChar[at];
    if (index.isTextChar[at] && charPos != null && charPos + (index.editorLengthOfChar[at] ?? 1) === pos) return at + 1;
  }
  for (let at = 0; at < index.normalLength; at += 1) {
    if (index.editorPosOfChar[at] === pos) return at;
  }
  for (let at = 0; at < index.normalLength; at += 1) {
    const charPos = index.editorPosOfChar[at];
    if (charPos != null && charPos > pos) return at;
  }
  return index.normalLength;
}

/** An editor selection as normal text: the quote its characters carry
 *  plus the plain context either side (plain characters only -- editor
 *  offsets never travel as identity). Context slices count code
 *  points. Null when the selection covers no character (an empty
 *  caret, or block tokens alone). */
export function editorSelectionToNormal(
  index: AnchorIndex,
  from: number,
  to: number,
): {
  quote: string;
  contextBefore: string;
  contextAfter: string;
  startN: number;
  endN: number;
} | null {
  const lo = Math.min(from, to);
  const hi = Math.max(from, to);
  let startN = -1;
  let endN = -1;
  for (let at = 0; at < index.normalLength; at += 1) {
    const charPos = index.editorPosOfChar[at];
    if (charPos === null || charPos === undefined) continue;
    if (charPos >= lo && startN === -1) startN = at;
    if (charPos < hi) endN = at + 1;
  }
  if (startN === -1 || endN <= startN) return null;
  return {
    quote: index.normalChars.slice(startN, endN).join(""),
    contextBefore: index.normalChars
      .slice(Math.max(0, startN - SELECTION_CONTEXT_CHARACTERS), startN)
      .join(""),
    contextAfter: index.normalChars
      .slice(endN, endN + SELECTION_CONTEXT_CHARACTERS)
      .join(""),
    startN,
    endN,
  };
}