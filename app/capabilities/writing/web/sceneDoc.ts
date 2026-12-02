/**
 * The scene editor's bridge between canonical `scene-prose/2` text and the
 * TipTap document.
 *
 * The bridge is transport, not a second contract: both directions go through
 * the shared content module. Initialization parses canonical text and the
 * editor's document is only ever a view of it; `onUpdate` serializes the
 * document back with the same serializer the import, word count and prompt
 * paths use. An unchanged document therefore produces identical bytes.
 */
import type { JSONContent } from "@tiptap/core";

import {
  canonicalize,
  SCENE_PROFILE_ID,
  serializeDocument,
  type Block,
  type Document,
  type Inline,
} from "@shell/lib/content";

type Mark = { type: "bold" } | { type: "italic" };

function inlineJson(nodes: Inline[], marks: Mark[] = []): JSONContent[] {
  return nodes.flatMap((node) => {
    switch (node.type) {
      case "text":
        return node.value === ""
          ? []
          : [{ type: "text", text: node.value, ...(marks.length > 0 ? { marks } : {}) }];
      case "break":
        return [{ type: "hardBreak" }];
      case "emphasis":
        return inlineJson(node.children, [...marks, { type: "italic" }]);
      case "strong":
        return inlineJson(node.children, [...marks, { type: "bold" }]);
      case "link":
        // The scene profile degrades links before this point.
        return inlineJson(node.children, marks);
    }
  });
}

function blockJson(block: Block): JSONContent | null {
  if (block.type === "paragraph") {
    const content = inlineJson(block.children);
    return content.length === 0 ? { type: "paragraph" } : { type: "paragraph", content };
  }
  if (block.type === "thematicBreak") return { type: "horizontalRule" };
  if (block.type === "list") {
    const items: JSONContent[] = block.items.map((item) => {
      const content = item.flatMap((child) => {
        const json = blockJson(child);
        return json === null ? [] : [json];
      });
      // TipTap's listItem needs a block; an empty item cannot be stored by
      // the normalizer, but the fallback keeps an imported edge doc valid.
      return { type: "listItem", content: content.length === 0 ? [{ type: "paragraph" }] : content };
    });
    return block.ordered
      ? { type: "orderedList", attrs: { start: block.start }, content: items }
      : { type: "bulletList", content: items };
  }
  // The scene profile normalizes every other block to a paragraph.
  return null;
}

export function sceneDocFromText(text: string): JSONContent {
  const { document } = canonicalize(text, SCENE_PROFILE_ID);
  const content = document.children.flatMap((block) => {
    const json = blockJson(block);
    return json === null ? [] : [json];
  });
  return { type: "doc", content: content.length === 0 ? [{ type: "paragraph" }] : content };
}

type Run = { value: string; bold: boolean; italic: boolean };

function wrapRun(run: Run): Inline {
  const text: Inline = { type: "text", value: run.value };
  const italic: Inline = run.italic ? { type: "emphasis", children: [text] } : text;
  return run.bold ? { type: "strong", children: [italic] } : italic;
}

function paragraphInlines(content: JSONContent[]): Inline[] {
  const out: Inline[] = [];
  let pending: Run | null = null;

  const flush = () => {
    if (pending !== null && pending.value !== "") out.push(wrapRun(pending));
    pending = null;
  };

  for (const child of content) {
    if (child.type === "hardBreak") {
      flush();
      out.push({ type: "break" });
      continue;
    }
    if (child.type !== "text") continue;
    const value = child.text ?? "";
    const bold = child.marks?.some((mark) => mark.type === "bold") ?? false;
    const italic = child.marks?.some((mark) => mark.type === "italic") ?? false;
    if (pending === null || pending.bold !== bold || pending.italic !== italic) {
      flush();
      pending = { value, bold, italic };
    } else {
      pending.value += value;
    }
  }
  flush();
  return out;
}

function blocksFromDoc(nodes: JSONContent[]): Block[] {
  return nodes.flatMap((node) => {
    const block = blockFromDoc(node);
    return block === null ? [] : [block];
  });
}

function blockFromDoc(node: JSONContent): Block | null {
  if (node.type === "paragraph") {
    return { type: "paragraph", children: paragraphInlines(node.content ?? []) };
  }
  if (node.type === "horizontalRule") return { type: "thematicBreak" };
  if (node.type === "bulletList" || node.type === "orderedList") {
    const items = (node.content ?? []).map((item) => blocksFromDoc(item.content ?? []));
    const start =
      node.type === "orderedList" && typeof node.attrs?.start === "number"
        ? node.attrs.start
        : 1;
    return { type: "list", ordered: node.type === "orderedList", start, items };
  }
  return null;
}

export function sceneTextFromDoc(json: JSONContent): string {
  const document: Document = { type: "document", children: blocksFromDoc(json.content ?? []) };
  return serializeDocument(document, SCENE_PROFILE_ID);
}

/** A tolerant plain projection for the streaming face: markers vanish, the
 *  words stay readable even while the model is still writing them. */
export function scenePlainText(text: string): string {
  return canonicalize(text, SCENE_PROFILE_ID).plain;
}
