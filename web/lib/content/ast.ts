/**
 * The typed content AST shared by the scene and entity profiles.
 *
 * Canonical text stays the storage format; this tree is the one shape the
 * parser, normalizer, serializer, renderer, editor bridge and plain-text
 * projection agree on. A profile decides which nodes survive normalization;
 * the AST itself carries every CommonMark node the parser can produce so the
 * normalizer can report what it degraded.
 */

export type ProfileId = "scene-prose/1" | "scene-prose/2" | "entity-dossier/1";

export type Inline =
  | { type: "text"; value: string }
  | { type: "break" }
  | { type: "emphasis"; children: Inline[] }
  | { type: "strong"; children: Inline[] }
  | { type: "link"; url: string; children: Inline[] };

export type Block =
  | { type: "paragraph"; children: Inline[] }
  | { type: "heading"; level: number; children: Inline[] }
  | { type: "thematicBreak" }
  | { type: "blockquote"; children: Block[] }
  | { type: "list"; ordered: boolean; start: number; items: Block[][] };

export type Document = { type: "document"; children: Block[] };

/** Inline nodes the parser can produce; the normalizer filters or degrades
 *  the raw-only kinds. Children stay raw so an image can sit inside a link. */
export type RawInline =
  | { type: "text"; value: string }
  | { type: "break" }
  | { type: "emphasis"; children: RawInline[] }
  | { type: "strong"; children: RawInline[] }
  | { type: "link"; url: string; children: RawInline[] }
  | { type: "code"; value: string }
  | { type: "image"; alt: string; url: string }
  | { type: "html"; value: string };

/** Block nodes the parser can produce; containers recurse over raw blocks so
 *  a code block or HTML block can appear anywhere before normalization. */
export type RawBlock =
  | { type: "paragraph"; children: RawInline[] }
  | { type: "heading"; level: number; children: RawInline[] }
  | { type: "thematicBreak" }
  | { type: "blockquote"; children: RawBlock[] }
  | { type: "list"; ordered: boolean; start: number; items: RawBlock[][] }
  | { type: "codeBlock"; value: string }
  | { type: "htmlBlock"; value: string }
  /** CommonMark metadata (link definitions) — no rendered content. */
  | { type: "drop" };

export type RawDocument = { type: "document"; children: RawBlock[] };

/** One construct the profile had to change, with what it became. */
export type Normalization = {
  surface: "scene" | "entity";
  construct: string;
  action: string;
};

export type Normalized = {
  document: Document;
  normalizations: Normalization[];
};

export type Canonicalized = {
  text: string;
  document: Document;
  plain: string;
  normalizations: Normalization[];
};
