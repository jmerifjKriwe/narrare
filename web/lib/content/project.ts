/** The plain-text projection: what word count, search, excerpts and AI
 *  context read. Inline marks vanish; block markers vanish; breaks stay. */
import type { Block, Document, Inline } from "./ast";

function projectInlines(nodes: Inline[]): string {
  return nodes
    .map((node) => {
      switch (node.type) {
        case "text":
          return node.value;
        case "break":
          return "\n";
        default:
          return projectInlines(node.children);
      }
    })
    .join("");
}

function projectBlocks(blocks: Block[]): string {
  return blocks
    .map((block) => {
      switch (block.type) {
        case "paragraph":
        case "heading":
          return projectInlines(block.children);
        case "thematicBreak":
          return "";
        case "blockquote":
          return projectBlocks(block.children);
        case "list":
          return block.items.map((item) => projectBlocks(item)).join("\n");
        default:
        return "";
      }
    })
    .filter((text) => text.trim() !== "")
    .join("\n\n");
}

export function projectDocument(document: Document): string {
  return projectBlocks(document.children);
}

export function projectInlinesPlain(nodes: Inline[]): string {
  return projectInlines(nodes);
}
