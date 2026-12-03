/**
 * Clipboard handling for the scene editor.
 *
 * Paste and drop go through the same `scene-prose/2` pipeline the editor and
 * the service use. Plain text is parsed as canonical Markdown, so pasted
 * `**bold**` becomes a real mark, a pasted list stays a real list, and a
 * pasted `# heading` degrades to a paragraph with a visible report. Rich
 * clipboard HTML that carries only supported formatting (marks and lists) is
 * left to ProseMirror (so copied bold stays bold and a copied list keeps its
 * shape); HTML that carries a heading, code, table, quote, image or link is
 * normalized and reported. HTML-only payloads degrade to their text rather
 * than being dropped.
 */
import { canonicalize, SCENE_PROFILE_ID } from "@shell/lib/content";

export type ClipboardPayload = {
  text: string;
  html: string;
  /** MIME types of any files on the clipboard, in clipboard order. */
  files: readonly string[];
};

export type PastedScene = {
  /** Stable construct keys the report names. */
  constructs: string[];
  /** Canonical text to insert, or null when ProseMirror should keep the slice. */
  insert: string | null;
  /** Nothing insertable (an image or other unsupported file). */
  blocked: boolean;
  /** The paste or drop was consumed. */
  handled: boolean;
};

const TAG_CONSTRUCTS: ReadonlyArray<readonly [RegExp, string]> = [
  [/<h[1-6]\b/i, "heading"],
  [/<pre\b/i, "code_block"],
  [/<code\b/i, "code"],
  [/<blockquote\b/i, "blockquote"],
  [/<table\b/i, "table"],
  [/<img\b/i, "image"],
  [/<a\b/i, "link"],
];

/** Elements whose text is a block of its own; a separator belongs between
 *  them, or `<h1>Titel</h1><p>Text.</p>` reads as `TitelText.`. */
const BLOCK_ELEMENTS = new Set([
  "ADDRESS", "ARTICLE", "ASIDE", "BLOCKQUOTE", "BR", "DD", "DIV", "DL", "DT",
  "FIELDSET", "FIGCAPTION", "FIGURE", "FOOTER", "FORM", "H1", "H2", "H3", "H4",
  "H5", "H6", "HEADER", "HR", "LI", "MAIN", "NAV", "OL", "P", "PRE", "SECTION",
  "TABLE", "TBODY", "TD", "TFOOT", "TH", "THEAD", "TR", "UL",
]);

const BLOCK_TAG =
  /<\/?(?:address|article|aside|blockquote|br|dd|div|dl|dt|fieldset|figcaption|figure|footer|form|h[1-6]|header|hr|li|main|nav|ol|p|pre|section|table|tbody|td|tfoot|th|thead|tr|ul)\b[^>]*>/gi;

function textOf(node: ChildNode): string {
  if (node.nodeType === 3) return node.textContent ?? "";
  if (node.nodeType !== 1) return "";
  const element = node as Element;
  if (element.tagName === "BR") return " ";
  const inner = Array.from(element.childNodes).map(textOf).join("");
  return BLOCK_ELEMENTS.has(element.tagName) ? ` ${inner} ` : inner;
}

const ENTITIES: Readonly<Record<string, string>> = {
  "&nbsp;": " ",
  "&amp;": "&",
  "&lt;": "<",
  "&gt;": ">",
  "&quot;": '"',
  "&#39;": "'",
};

/** Decode the known entities in ONE pass. Sequential replacements would turn
 *  `&amp;lt;` into `<` instead of the literal `&lt;` it spells. */
function decodeEntities(value: string): string {
  return value.replace(/&(?:nbsp|amp|lt|gt|quot|#39);/gi, (entity) => {
    return ENTITIES[entity.toLowerCase()] ?? entity;
  });
}

/** Strip a tag fragment without a backtracking regex: every `<...>` pair
 *  disappears, its text stays. */
function stripInlineTags(fragment: string): string {
  let out = "";
  let inTag = false;
  for (const character of fragment) {
    if (character === "<") {
      inTag = true;
    } else if (character === ">" && inTag) {
      inTag = false;
    } else if (!inTag) {
      out += character;
    }
  }
  return out;
}

/** The readable text of a clipboard HTML fragment, for the HTML-only path. */
export function textFromHtml(html: string): string {
  if (html === "") return "";
  if (typeof DOMParser !== "undefined") {
    const parsed = new DOMParser().parseFromString(html, "text/html");
    return Array.from(parsed.body.childNodes)
      .map(textOf)
      .join("")
      .replace(/\s+/g, " ")
      .trim();
  }
  // Node (unit tests) without a DOM: block tags separate, inline tags vanish,
  // the common entities come back — the same text the DOM walk reads.
  return decodeEntities(stripInlineTags(html.replace(BLOCK_TAG, " ")))
    .replace(/\s+/g, " ")
    .trim();
}

function fileConstructs(files: readonly string[], constructs: Set<string>): void {
  for (const type of files) {
    if (type.startsWith("image/")) constructs.add("image");
    else constructs.add("file");
  }
}

export function inspectClipboard(payload: ClipboardPayload): PastedScene {
  const constructs = new Set<string>();
  for (const [pattern, construct] of TAG_CONSTRUCTS) {
    if (pattern.test(payload.html)) constructs.add(construct);
  }
  // A fenced block also contains <code>; report the block, not both.
  if (constructs.has("code_block")) constructs.delete("code");
  fileConstructs(payload.files, constructs);

  if (payload.text === "") {
    const keys = [...constructs];
    if (keys.length === 0) {
      return { constructs: [], insert: null, blocked: false, handled: false };
    }
    const projected = textFromHtml(payload.html);
    if (projected === "") {
      // A file (or an image tag with no text): nothing insertable.
      return { constructs: keys, insert: null, blocked: true, handled: true };
    }
    // HTML-only content with words: degrade its text instead of dropping it.
    const result = canonicalize(projected, SCENE_PROFILE_ID);
    for (const normalization of result.normalizations) constructs.add(normalization.construct);
    return { constructs: [...constructs], insert: result.text, blocked: false, handled: true };
  }

  // Rich HTML without an unsupported construct: keep ProseMirror's slice so
  // supported marks (copied bold/italic) survive the round trip.
  if (payload.html !== "" && constructs.size === 0) {
    return { constructs: [], insert: null, blocked: false, handled: false };
  }

  const result = canonicalize(payload.text, SCENE_PROFILE_ID);
  for (const normalization of result.normalizations) constructs.add(normalization.construct);
  return {
    constructs: [...constructs],
    insert: result.text,
    blocked: false,
    handled: true,
  };
}
