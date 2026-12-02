/**
 * Clipboard handling for the scene editor.
 *
 * Paste and drop go through the same `scene-prose/1` pipeline the editor and
 * the service use. Plain text is parsed as canonical Markdown, so pasted
 * `**bold**` becomes a real mark and a pasted `# heading` degrades to a
 * paragraph with a visible report. Rich clipboard HTML that carries only
 * supported formatting is left to ProseMirror (so copied bold stays bold);
 * HTML that carries a heading, list, code, table, quote, image or link is
 * normalized and reported. HTML-only payloads degrade to their text rather
 * than being dropped.
 */
import { canonicalize } from "@shell/lib/content";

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
  [/<(?:ul|ol)\b/i, "list"],
  [/<pre\b/i, "code_block"],
  [/<code\b/i, "code"],
  [/<blockquote\b/i, "blockquote"],
  [/<table\b/i, "table"],
  [/<img\b/i, "image"],
  [/<a\b/i, "link"],
];

/** The readable text of a clipboard HTML fragment, for the HTML-only path. */
export function textFromHtml(html: string): string {
  if (html === "") return "";
  if (typeof DOMParser !== "undefined") {
    const parsed = new DOMParser().parseFromString(html, "text/html");
    return (parsed.body.textContent ?? "").replace(/\s+/g, " ").trim();
  }
  // Node (unit tests) without a DOM: tags out, the common entities back in.
  return html
    .replace(/<(script|style)\b[^>]*>[\s\S]*?<\/\1>/gi, " ")
    .replace(/<[^>]+>/g, " ")
    .replace(/&nbsp;/gi, " ")
    .replace(/&amp;/gi, "&")
    .replace(/&lt;/gi, "<")
    .replace(/&gt;/gi, ">")
    .replace(/&quot;/gi, '"')
    .replace(/&#39;/gi, "'")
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
    const result = canonicalize(projected, "scene-prose/1");
    for (const normalization of result.normalizations) constructs.add(normalization.construct);
    return { constructs: [...constructs], insert: result.text, blocked: false, handled: true };
  }

  // Rich HTML without an unsupported construct: keep ProseMirror's slice so
  // supported marks (copied bold/italic) survive the round trip.
  if (payload.html !== "" && constructs.size === 0) {
    return { constructs: [], insert: null, blocked: false, handled: false };
  }

  const result = canonicalize(payload.text, "scene-prose/1");
  for (const normalization of result.normalizations) constructs.add(normalization.construct);
  return {
    constructs: [...constructs],
    insert: result.text,
    blocked: false,
    handled: true,
  };
}
