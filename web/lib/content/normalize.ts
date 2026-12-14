/**
 * Profile filtering and deterministic degradation.
 *
 * Every unsupported construct becomes a documented text fallback and one
 * `Normalization` entry; nothing is silently dropped. The entity profile
 * additionally drops a leading H1 whose text equals the entity's name,
 * because the dossier header already carries that name.
 */
import type {
  Block,
  Document,
  Inline,
  Normalization,
  Normalized,
  ProfileId,
  RawBlock,
  RawDocument,
  RawInline,
} from "./ast";
import { PROFILES, safeLinkUrl, type Profile } from "./profiles";

export type NormalizeOptions = { name?: string };

function report(
  normalizations: Normalization[],
  profile: Profile,
  construct: string,
  action: string,
): void {
  normalizations.push({ surface: profile.surface, construct, action });
}

function inlineText(nodes: Inline[]): string {
  return nodes
    .map((node) => {
      switch (node.type) {
        case "text":
          return node.value;
        case "break":
          return "\n";
        default:
          return inlineText(node.children);
      }
    })
    .join("");
}

/** Trailing spaces/tabs off one line, without a backtracking regex. */
function trimEndSpaces(value: string): string {
  let end = value.length;
  while (end > 0 && (value[end - 1] === " " || value[end - 1] === "\t")) end -= 1;
  return value.slice(0, end);
}

/** Trim leading and trailing hard breaks: a break at the edge of a block or
 *  mark renders nothing and cannot be re-serialized stably. */
function trimBreaks(nodes: Inline[]): Inline[] {
  let start = 0;
  let end = nodes.length;
  while (start < end && nodes[start]?.type === "break") start += 1;
  while (end > start && nodes[end - 1]?.type === "break") end -= 1;
  return nodes.slice(start, end);
}

/** Trim trailing spaces before a break (a source hard-break artefact), merge
 *  neighbouring text nodes and adjacent marks of one kind, so the AST has one
 *  canonical shape and adjacent `*` delimiters cannot pile up. */
function cleanInlines(nodes: Inline[]): Inline[] {
  const out: Inline[] = [];
  for (const node of nodes) {
    if (node.type === "text") {
      const value = node.value;
      if (value === "") continue;
      const previous = out[out.length - 1];
      if (previous?.type === "text") previous.value += value;
      else out.push({ type: "text", value });
      continue;
    }
    if (node.type === "break") {
      const previous = out[out.length - 1];
      if (previous?.type === "text") previous.value = trimEndSpaces(previous.value);
      out.push(node);
      continue;
    }
    if (node.type === "emphasis" || node.type === "strong") {
      const children = trimBreaks(cleanInlines(node.children));
      const previous = out[out.length - 1];
      if (previous?.type === node.type) {
        previous.children = cleanInlines([...previous.children, ...children]);
      } else {
        out.push({ type: node.type, children });
      }
      continue;
    }
    out.push({ ...node, children: cleanInlines(node.children) });
  }
  return out;
}

function textInline(value: string): Inline {
  return { type: "text", value };
}

/** A single newline is a hard break in the scene profile; an entity
 *  paragraph keeps CommonMark soft breaks and therefore a space. */
function textInlines(value: string, profile: Profile): Inline[] {
  if (profile.surface === "entity") return value.includes("\n") ? [textInline(value.replace(/\n/g, " "))] : [textInline(value)];
  const parts = value.split("\n");
  const out: Inline[] = [];
  parts.forEach((part, index) => {
    if (index > 0) out.push({ type: "break" });
    if (part !== "") out.push(textInline(part));
  });
  return out;
}

function downgradeInline(
  node: Extract<RawInline, { type: "code" | "image" | "html" }>,
  profile: Profile,
  normalizations: Normalization[],
): Inline[] {
  switch (node.type) {
    case "code":
      report(normalizations, profile, "code", "text");
      return node.value === "" ? [] : textInlines(node.value, profile);
    case "image":
      report(normalizations, profile, "image", "alt_text");
      return node.alt === "" ? [] : textInlines(node.alt, profile);
    case "html":
      report(normalizations, profile, "raw_html", "text");
      return node.value === "" ? [] : textInlines(node.value, profile);
  }
}

function normalizeInline(
  node: RawInline,
  profile: Profile,
  normalizations: Normalization[],
): Inline[] {
  switch (node.type) {
    case "text":
      return textInlines(node.value, profile);
    case "break":
      return [{ type: "break" }];
    case "emphasis":
      if (!profile.emphasis) {
        report(normalizations, profile, "emphasis", "text");
        return normalizeInlines(node.children, profile, normalizations);
      }
      return [{ type: "emphasis", children: normalizeInlines(node.children, profile, normalizations) }];
    case "strong":
      if (!profile.strong) {
        report(normalizations, profile, "strong", "text");
        return normalizeInlines(node.children, profile, normalizations);
      }
      return [{ type: "strong", children: normalizeInlines(node.children, profile, normalizations) }];
    case "link": {
      const children = normalizeInlines(node.children, profile, normalizations);
      if (profile.links && safeLinkUrl(node.url)) {
        return [{ type: "link", url: node.url.trim(), children }];
      }
      report(normalizations, profile, "link", "link_text");
      return children;
    }
    case "code":
    case "image":
    case "html":
      return downgradeInline(node, profile, normalizations);
  }
}

function normalizeInlines(
  nodes: RawInline[],
  profile: Profile,
  normalizations: Normalization[],
): Inline[] {
  return cleanInlines(nodes.flatMap((node) => normalizeInline(node, profile, normalizations)));
}

function paragraphFrom(text: string, profile: Profile): Block {
  return { type: "paragraph", children: textInlines(text, profile) };
}

function normalizeBlocks(
  blocks: RawBlock[],
  profile: Profile,
  normalizations: Normalization[],
): Block[] {
  const out: Block[] = [];
  for (const block of blocks) {
    switch (block.type) {
      case "paragraph": {
        const children = trimBreaks(normalizeInlines(block.children, profile, normalizations));
        if (inlineText(children).trim() !== "") out.push({ type: "paragraph", children });
        break;
      }
      case "heading": {
        const children = normalizeInlines(block.children, profile, normalizations);
        if (inlineText(children).trim() === "") break;
        if (profile.headings) {
          out.push({ type: "heading", level: Math.min(6, Math.max(1, block.level)), children });
        } else {
          report(normalizations, profile, "heading", "paragraph");
          out.push({ type: "paragraph", children });
        }
        break;
      }
      case "thematicBreak":
        if (profile.thematicBreaks) out.push({ type: "thematicBreak" });
        else report(normalizations, profile, "thematic_break", "dropped");
        break;
      case "blockquote": {
        const inner = normalizeBlocks(block.children, profile, normalizations);
        if (profile.blockquotes) {
          if (inner.length > 0) out.push({ type: "blockquote", children: inner });
        } else {
          report(normalizations, profile, "blockquote", "paragraph");
          out.push(...inner);
        }
        break;
      }
      case "list": {
        const items = block.items
          .map((item) => normalizeBlocks(item, profile, normalizations))
          .filter((item) => item.length > 0);
        if (profile.lists) {
          if (items.length > 0) {
            out.push({ type: "list", ordered: block.ordered, start: block.start, items });
          }
        } else {
          report(normalizations, profile, "list", "paragraph");
          for (const item of items) out.push(...item);
        }
        break;
      }
      case "codeBlock":
        report(normalizations, profile, "code_block", "text");
        if (block.value.trim() !== "") {
          out.push(
            paragraphFrom(
              block.value.split(/\s+/).filter((part) => part !== "").join(" "),
              profile,
            ),
          );
        }
        break;
      case "htmlBlock":
        report(normalizations, profile, "raw_html", "text");
        if (block.value.trim() !== "") {
          out.push(paragraphFrom(block.value, profile));
        }
        break;
      case "drop":
        break;
    }
  }
  return out;
}

/** Drop a leading H1 whose text equals the entity's name (§4.3). */
function dropDuplicateTitle(
  document: Document,
  name: string,
  normalizations: Normalization[],
): void {
  const first = document.children[0];
  if (first?.type !== "heading" || first.level !== 1) return;
  if (inlineText(first.children).trim().toLocaleLowerCase() !== name.trim().toLocaleLowerCase()) {
    return;
  }
  document.children.shift();
  normalizations.push({ surface: "entity", construct: "heading", action: "dropped" });
}

export function normalizeDocument(
  raw: RawDocument,
  profileId: ProfileId,
  options: NormalizeOptions = {},
): Normalized {
  const profile = PROFILES[profileId];
  const normalizations: Normalization[] = [];
  const document: Document = {
    type: "document",
    children: normalizeBlocks(raw.children, profile, normalizations),
  };
  if (profile.surface === "entity" && options.name != null && options.name.trim() !== "") {
    dropDuplicateTitle(document, options.name, normalizations);
  }
  return { document, normalizations };
}
