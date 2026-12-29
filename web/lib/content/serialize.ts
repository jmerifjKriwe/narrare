/**
 * Deterministic canonical-text serializer.
 *
 * The same AST must produce the same bytes every time. Paragraphs are
 * separated by one blank line, a single newline is a scene hard break, entity
 * hard breaks use the backslash form (no trailing spaces), lists are tight
 * and indent nested blocks by four spaces, and literal text that would be
 * read as syntax is escaped. The escape set is pinned by the shared corpus.
 *
 * Delimiter choice is part of the contract: `*`/`**` is the default, but a
 * mark whose delimiter would touch another `*` (a neighbouring mark, or a
 * marker on the next line) switches to `_`/`__` when that underscore is
 * flanked by non-word characters. Without this, canonical text such as
 * `*a**b*` reparses as literal asterisks.
 */
import type { Block, Document, Inline, ProfileId } from "./ast";
import { PROFILES, type Profile } from "./profiles";
import { requireDefined } from "../requireDefined";

const WORD = /[\p{L}\p{N}]/u;

function isWord(character: string): boolean {
  return character !== "" && WORD.test(character);
}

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

type Part =
  | { kind: "text"; text: string }
  | { kind: "mark"; inner: string; strong: boolean }
  | { kind: "link"; inner: string; url: string };

function firstCharacter(part: Part | undefined): string {
  if (part === undefined) return "";
  return part.kind === "text" ? part.text.slice(0, 1) : part.kind === "link" ? "[" : part.inner.slice(0, 1);
}

function serializeInlines(nodes: Inline[], profile: Profile): string {
  const parts: Part[] = nodes.map((node) => {
    switch (node.type) {
      case "text":
        return { kind: "text", text: escapeText(node.value) };
      case "break":
        return { kind: "text", text: profile.surface === "entity" ? "\\\n" : "\n" };
      case "emphasis":
        return { kind: "mark", inner: serializeInlines(node.children, profile), strong: false };
      case "strong":
        return { kind: "mark", inner: serializeInlines(node.children, profile), strong: true };
      case "link":
        return {
          kind: "link",
          inner: serializeInlines(node.children, profile),
          url: node.url,
        };
      default:
      return { kind: "text", text: "" };
    }
  });

  let out = "";
  for (const [index, part] of parts.entries()) {
    if (part.kind === "text") {
      out += part.text;
      continue;
    }
    if (part.kind === "link") {
      out += `[${part.inner}](${part.url})`;
      continue;
    }
    const previous = out.slice(-1);
    const next = firstCharacter(parts[index + 1]);
    const first = part.inner.slice(0, 1);
    const last = part.inner.slice(-1);
    const collides = previous === "*" || first === "*" || last === "*" || next === "*";
    const underscoreSafe = !isWord(previous) && !isWord(next);
    const delimiter = collides && underscoreSafe ? (part.strong ? "__" : "_") : part.strong ? "**" : "*";
    out += `${delimiter}${part.inner}${delimiter}`;
  }
  return out;
}

/** A paragraph line that would open a block gets its marker escaped. Every
 *  line is guarded: a scene hard break starts a new line inside the same
 *  paragraph, and a heading, quote or list marker there would otherwise
 *  reclassify on the next read. */
function guardBlockStart(text: string): string {
  return text
    .split("\n")
    .map((line) => {
      const marker = /^([ \t]*)(#{1,6}(?=[ \t]|$)|>|[-+](?=[ \t]|$)|(\d{1,9})([.)])(?=[ \t]|$))/.exec(
        line,
      );
      if (marker) {
        const indent = requireDefined(marker[1], "serialize: block marker indent");
        const body = line.slice(indent.length);
        // The backslash must escape the punctuation that forms the marker,
        // not the first digit: `1\.` is an escape, `\1.` is not.
        const at = marker[3] == null ? 0 : marker[3].length;
        return `${indent}${body.slice(0, at)}\\${body.slice(at)}`;
      }
      if (/^[ \t]*(-{3,}|_{3,})[ \t]*$/.test(line)) {
        return `\\${line}`;
      }
      return line;
    })
    .join("\n");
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
          // A first block that is not a paragraph (a nested list, a divider)
          // cannot share the marker's line: `- ---` reparses as a top-level
          // thematic break. Put the marker alone and indent the block.
          if (item[0]?.type !== "paragraph") {
            return `${prefix.trimEnd()}\n${indentBlock(body, "    ")}`;
          }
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

function trimLineEnds(text: string): string {
  return text
    .split("\n")
    .map((line) => {
      let end = line.length;
      while (end > 0 && (line[end - 1] === " " || line[end - 1] === "\t")) end -= 1;
      return line.slice(0, end);
    })
    .join("\n");
}

export function serializeDocument(document: Document, profileId: ProfileId): string {
  const profile = PROFILES[profileId];
  return document.children
    .map((block) => trimLineEnds(serializeBlock(block, profile)))
    .filter((block) => block !== "")
    .join("\n\n");
}
