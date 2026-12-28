/**
 * The zen-focus plugin, split out of SceneEditor.tsx: dimming everything
 * outside the current block while zen mode holds focus. The facade
 * registers `zenFocusExtension`.
 */

import { Extension } from "@tiptap/core";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import type { Node } from "@tiptap/pm/model";
import type { Selection } from "@tiptap/pm/state";
import { Decoration, DecorationSet } from "@tiptap/pm/view";
import { activeSentence, type ZenFocusMode } from "./zenTimer";


// --- The zen focus dimming (W4 Task 18) -------------------------------------
//
// The draft's Absatz-/Satz-/Normal presets, frontend-real (D6): a decoration
// plugin that dims everything outside the caret's paragraph (Absatz) or
// sentence (Satz) and dims nothing at all (Normal). The mode arrives as a
// meta transaction (the zen surface's segment control), the decorations
// recompute on every doc change and selection move — the dimming follows
// the caret honestly. The classes ride globals.css (.zen-dim-block,
// .zen-dim-inline, .zen-active-block); the sentence geometry is the zen
// seam's pure splitter (zenTimer.ts), the position mapping here is the
// document's own — a hard break is whitespace to the splitter but carries
// no text position, so the inline spans never swallow it.

/** The plugin's meta key — the mode transaction's own door. */
export const ZEN_FOCUS = new PluginKey("zenFocus");


interface ZenFocusPluginState {
  mode: ZenFocusMode;
  decorations: DecorationSet;
}


/** One textblock's characters with their DOCUMENT positions: text nodes
 *  map one-to-one, a hard break reads as whitespace to the sentence
 *  splitter but is not decoratable text (it has no text position). */
function textblockCharMap(node: Node, blockFrom: number) {
  const chars: string[] = [];
  const positions: number[] = [];
  const decoratable: boolean[] = [];
  node.forEach((child, offset) => {
    const text = child.text;
    if (child.isText && text != null) {
      for (let at = 0; at < text.length; at += 1) {
        const ch = text[at];
        if (ch !== undefined) chars.push(ch);
        positions.push(blockFrom + offset + at);
        decoratable.push(true);
      }
    } else if (child.type.name === "hardBreak") {
      chars.push("\n");
      positions.push(blockFrom + offset);
      decoratable.push(false);
    }
  });
  return { text: chars.join(""), positions, decoratable };
}


/** The inline spans one dim range asks for — consecutive decoratable
 *  characters grouped, a hard break (or any gap) splitting the span. */
function dimRange(
  from: number,
  to: number,
  map: ReturnType<typeof textblockCharMap>,
  decos: Decoration[],
): void {
  let start = -1;
  for (let at = from; at <= to; at += 1) {
    const solid = at < to && map.decoratable[at];
    if (solid && start === -1) start = at;
    if (!solid && start !== -1) {
      const spanFrom = map.positions[start];
      const spanTo = map.positions[at - 1];
      if (spanFrom !== undefined && spanTo !== undefined)
        decos.push(Decoration.inline(spanFrom, spanTo + 1, { class: "zen-dim-inline" }));
      start = -1;
    }
  }
}


/** The decorations one mode asks for on the current document and caret. */
function focusDecorations(mode: ZenFocusMode, doc: Node, selection: Selection): DecorationSet {
  if (mode === "normal") return DecorationSet.empty;
  const head = selection.head;
  const decos: Decoration[] = [];
  if (mode === "paragraph") {
    // The top-level block the caret sits in stands; every other dims. The
    // prose is flat paragraphs (the StarterKit's prose-only set), so the
    // document's own children are the blocks.
    let activeIndex = -1;
    let at = 0;
    let index = 0;
    doc.forEach((node) => {
      if (head >= at && head <= at + node.nodeSize) activeIndex = index;
      at += node.nodeSize;
      index += 1;
    });
    at = 0;
    index = 0;
    doc.forEach((node) => {
      const cls = index === activeIndex ? "zen-active-block" : "zen-dim-block";
      decos.push(Decoration.node(at, at + node.nodeSize, { class: cls }));
      at += node.nodeSize;
      index += 1;
    });
    return DecorationSet.create(doc, decos);
  }
  // Sentence mode: every textblock's text outside the caret's sentence
  // dims inline — the caret's block keeps its active span, every other
  // block dims wholly.
  doc.descendants((node, pos) => {
    if (!node.isTextblock) return;
    const map = textblockCharMap(node, pos + 1);
    if (map.text === "") return;
    const caretInside = head >= pos && head <= pos + node.nodeSize;
    let caretOffset = 0;
    if (caretInside) {
      for (const position of map.positions) {
        if (position < head) caretOffset += 1;
      }
    }
    const active = caretInside ? activeSentence(map.text, caretOffset) : null;
    if (active === null) {
      dimRange(0, map.text.length, map, decos);
      return;
    }
    if (active[0] > 0) dimRange(0, active[0], map, decos);
    if (active[1] < map.text.length) dimRange(active[1], map.text.length, map, decos);
  });
  return DecorationSet.create(doc, decos);
}


/** The focus plugin — one instance shared by every editor (the plugin
 *  STATE is per-editor, ProseMirror's own); the mode rides meta, the
 *  decorations follow the document and the caret. */
export const zenFocusExtension = Extension.create({
  name: "zenFocus",
  addProseMirrorPlugins() {
    return [
      new Plugin<ZenFocusPluginState>({
        key: ZEN_FOCUS,
        state: {
          init: () => ({ mode: "normal", decorations: DecorationSet.empty }),
          apply(tr, old) {
            const meta = tr.getMeta(ZEN_FOCUS) as ZenFocusMode | undefined;
            if (meta === undefined && !tr.docChanged && !tr.selectionSet) return old;
            const mode = meta ?? old.mode;
            return { mode, decorations: focusDecorations(mode, tr.doc, tr.selection) };
          },
        },
        props: {
          decorations(state) {
            return ZEN_FOCUS.getState(state)?.decorations ?? DecorationSet.empty;
          },
        },
      }),
    ];
  },
});
