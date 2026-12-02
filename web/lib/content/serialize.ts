/**
 * Deterministic canonical-text serializer.
 *
 * The same AST must produce the same bytes every time. Paragraphs are
 * separated by one blank line, a single newline is a scene hard break, entity
 * hard breaks use the backslash form (no trailing spaces), lists are tight
 * and indent nested blocks by four spaces, and literal text that would be
 * read as syntax is escaped. The escape set is pinned by the shared corpus.
 */
import type { Block, Document, Inline, ProfileId } from "./ast";
import { PROFILES, type Profile } from "./profiles";

function escapeText(value: string): string {
  return value
    .replace(/\\/g, "\\\\")
    .replace(/\*/g, "\\*")
    .replace(/_/g, "\\_")
    .replace(/`/g, "\\`")
    .replace(/\[/g, "\\[")
    .replace(/\]/g, "\\]")
    .replace(/</g, "\\<");
}

function serializeInlines(nodes: Inline[], profile: Profile): string {
  return nodes
    .map((node) => {
      switch (node.type) {
        case "text":
          return escapeText(node.value);
        case "break":
          return profile.surface === "entity" ? "\\\n" : "\n";
        case "emphasis":
          return `*${serializeInlines(node.children, profile)}*`;
        case "strong":
          return `**${serializeInlines(node.children, profile)}**`;
        case "link":
          return `[${serializeInlines(node.children, profile)}](${node.url})`;
      }
    })
    .join("");
}

/** A paragraph line that would open a block gets its marker escaped. */
function guardBlockStart(text: string): string {
  const newline = text.indexOf("\n");
  const first = newline === -1 ? text : text.slice(0, newline);
  const rest = newline === -1 ? "" : text.slice(newline);
  const marker = /^([ \t]*)(#{1,6}(?=[ \t]|$)|>|[-+](?=[ \t]|$)|(\d{1,9})([.)])(?=[ \t]|$))/.exec(
    first,
  );
  if (marker) {
    const indent = marker[1];
    const body = first.slice(indent.length);
    // The backslash must escape the punctuation that forms the marker, not
    // the first digit: `1\.` is an escape, `\1.` is not.
    const at = marker[3] == null ? 0 : marker[3].length;
    return `${indent}${body.slice(0, at)}\\${body.slice(at)}${rest}`;
  }
  if (/^[ \t]*(-{3,}|_{3,})[ \t]*$/.test(first)) {
    return `\\${first}${rest}`;
  }
  return text;
}

function indentBlock(text: string, indent: string): string {
  return text
    .split("\n")
    .map((line) => (line === "" ? "" : `${indent}${line}`))
    .join("\n");
}

function serializeBlock(block: Block, profile: Profile): string {
  switch (block.type) {
    case "paragraph":
      return guardBlockStart(serializeInlines(block.children, profile));
    case "heading":
      return `${"#".repeat(block.level)} ${serializeInlines(block.children, profile)}`;
    case "thematicBreak":
      return "---";
    case "blockquote": {
      const inner = block.children.map((child) => serializeBlock(child, profile)).join("\n\n");
      return inner
        .split("\n")
        .map((line) => (line === "" ? ">" : `> ${line}`))
        .join("\n");
    }
    case "list": {
      return block.items
        .map((item, index) => {
          const prefix = block.ordered ? `${block.start + index}. ` : "- ";
          const body = item.map((child) => serializeBlock(child, profile)).join("\n\n");
          const lines = body.split("\n");
          return lines
            .map((line, lineIndex) => {
              if (lineIndex === 0) return `${prefix}${line}`;
              return line === "" ? "" : indentBlock(line, "    ");
            })
            .join("\n");
        })
        .join("\n");
    }
  }
}

export function serializeDocument(document: Document, profileId: ProfileId): string {
  const profile = PROFILES[profileId];
  return document.children
    .map((block) => serializeBlock(block, profile).replace(/[ \t]+$/gm, ""))
    .filter((block) => block !== "")
    .join("\n\n");
}
