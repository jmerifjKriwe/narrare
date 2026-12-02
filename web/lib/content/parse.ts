/** Canonical text → the raw typed AST. One CommonMark parse, no profile yet. */
import { fromMarkdown } from "mdast-util-from-markdown";

import type { RawBlock, RawDocument, RawInline } from "./ast";

type Mdast = { type: string; [key: string]: unknown };

function children(node: Mdast): Mdast[] {
  return Array.isArray(node.children) ? (node.children as Mdast[]) : [];
}

function textOf(node: Mdast): string {
  return typeof node.value === "string" ? node.value : "";
}

function inlineChildren(nodes: Mdast[]): RawInline[] {
  return nodes.flatMap(inline);
}

function inline(node: Mdast): RawInline[] {
  switch (node.type) {
    case "text":
      return [{ type: "text", value: textOf(node) }];
    case "break":
      return [{ type: "break" }];
    case "emphasis":
      return [{ type: "emphasis", children: inlineChildren(children(node)) }];
    case "strong":
      return [{ type: "strong", children: inlineChildren(children(node)) }];
    case "link":
      return [
        {
          type: "link",
          url: typeof node.url === "string" ? node.url : "",
          children: inlineChildren(children(node)),
        },
      ];
    case "image":
      return [
        {
          type: "image",
          alt: typeof node.alt === "string" ? node.alt : "",
          url: typeof node.url === "string" ? node.url : "",
        },
      ];
    case "inlineCode":
      return [{ type: "code", value: textOf(node) }];
    case "html":
      return [{ type: "html", value: textOf(node) }];
    // Not CommonMark, but a parser extension could produce it: keep the text.
    default:
      return inlineChildren(children(node));
  }
}

function block(node: Mdast): RawBlock {
  switch (node.type) {
    case "paragraph":
      return { type: "paragraph", children: inlineChildren(children(node)) };
    case "heading":
      return {
        type: "heading",
        level: typeof node.depth === "number" ? node.depth : 1,
        children: inlineChildren(children(node)),
      };
    case "thematicBreak":
      return { type: "thematicBreak" };
    case "blockquote":
      return { type: "blockquote", children: children(node).map(block) };
    case "list":
      return {
        type: "list",
        ordered: node.ordered === true,
        start: typeof node.start === "number" ? node.start : 1,
        items: children(node).map((item) => children(item).map(block)),
      };
    case "code":
      return { type: "codeBlock", value: textOf(node) };
    case "html":
      return { type: "htmlBlock", value: textOf(node) };
    // Link reference definitions render nothing; they are metadata.
    case "definition":
      return { type: "drop" };
    default:
      return { type: "drop" };
  }
}

export function parseDocument(text: string): RawDocument {
  const root = fromMarkdown(text) as unknown as Mdast;
  return { type: "document", children: children(root).map(block) };
}
