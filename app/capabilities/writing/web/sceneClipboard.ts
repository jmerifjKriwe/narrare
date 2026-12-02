/**
 * Clipboard handling for the scene editor.
 *
 * Paste and drop go through the same `scene-prose/1` pipeline the editor and
 * the service use. Plain text is parsed as canonical Markdown, so pasted
 * `**bold**` becomes a real mark and a pasted `# heading` degrades to a
 * paragraph with a visible report. Rich clipboard HTML that carries only
 * supported formatting is left to ProseMirror (so copied bold stays bold);
 * HTML that carries a heading, list, code, table, quote, image or link is
 * normalized and reported.
 */
import { canonicalize } from "@shell/lib/content";

export type ClipboardPayload = {
  text: string;
  html: string;
  files: number;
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

export function inspectClipboard(payload: ClipboardPayload): PastedScene {
  const constructs = new Set<string>();
  for (const [pattern, construct] of TAG_CONSTRUCTS) {
    if (pattern.test(payload.html)) constructs.add(construct);
  }
  // A fenced block also contains <code>; report the block, not both.
  if (constructs.has("code_block")) constructs.delete("code");
  if (payload.files > 0) constructs.add("image");

  if (payload.text === "") {
    const keys = [...constructs];
    return {
      constructs: keys,
      insert: null,
      blocked: keys.length > 0,
      handled: keys.length > 0,
    };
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
