/**
 * The sink plugin: the ghost-proposal decoration, its DOM view and the
 * accept transaction, split out of SceneEditor.tsx. The editor facade
 * registers `sinkExtension` and re-exports the accept/focus helpers the
 * tests drive.
 */

import { Extension, type Editor } from "@tiptap/core";
import { Plugin, PluginKey, TextSelection, type Transaction } from "@tiptap/pm/state";
import { DOMSerializer, Fragment, Slice, type Node, type Schema } from "@tiptap/pm/model";
import { closeHistory } from "@tiptap/pm/history";
import { Decoration, DecorationSet, type EditorView } from "@tiptap/pm/view";
import { sceneDocFromText } from "./sceneDoc";
import type { SinkProposal } from "./chat/chatSinkState";
import { GHOST_PROSE } from "./ghostFaces";


/** The bar's gap under the seat — the one number the seat's style and the
 *  seat's guard share, so neither can drift. */
export const BAR_GAP = 10;


// --- The prose sink's preview (stage 2, spec 8.3) --------------------------
//
// The standing proposal renders doc-untouched: a widget decoration carries
// the ghost (imperative DOM from the parsed nodes — static content, no
// React inside the widget), and a replace additionally strikes the captured
// range inline. The plugin auto-clears its decorations on any docChanged
// transaction (spec 8.5.2's synchronous half); the page syncs the proposal
// in by meta. The accept/reject bar is React below, outside the textbox.

/** The plugin's meta key — the sink sync transaction's own door. */
export const SINK_PROPOSAL = new PluginKey("sinkProposal");


interface SinkPluginState {
  proposal: SinkProposal | null;
  decorations: DecorationSet;
}


const EMPTY_SINK: SinkPluginState = {
  proposal: null,
  decorations: DecorationSet.empty,
};


/** The proposal snapshot's stable identity — the widget spec's key and the
 *  sync effect's dedupe in one. The text rides the key: the same anchor
 *  re-proposed with a different answer must not reuse the old ghost DOM
 *  (the widget eq reads the key alone). */
export function sinkProposalKey(proposal: SinkProposal | null): string | null {
  if (proposal === null) return null;
  return JSON.stringify([
    proposal.sceneId,
    proposal.epoch,
    proposal.novelId,
    proposal.kind,
    proposal.from,
    proposal.to,
    proposal.anchor,
    proposal.head,
    proposal.text,
  ]);
}


/** The sink's parsed blocks (spec 8.3/8.4): ONE node construction serves
 *  the ghost preview's DOM and the accept transaction — the shapes the
 *  writer sees standing are the shapes acceptance splices. */
function sinkBlocks(schema: Schema, text: string): Node[] {
  const parsed = schema.nodeFromJSON(sceneDocFromText(text));
  const blocks: Node[] = [];
  parsed.content.forEach((child) => {
    blocks.push(child);
  });
  return blocks;
}


/** The ghost's DOM (spec 8.3): the parsed answer serialized through the
 *  editor's own schema. An insert of paragraph-only content unwraps to
 *  inline flow at the caret (tile 1 — the paragraph continues around it);
 *  block content, and every replace (tile 2 — ghost over the struck
 *  original, left rule), renders as blocks. */
function buildSinkGhostDOM(view: EditorView, proposal: SinkProposal): HTMLElement {
  const schema = view.state.schema;
  const serializer = DOMSerializer.fromSchema(schema);
  const blocks = sinkBlocks(schema, proposal.text);
  const doc = view.dom.ownerDocument;
  const paragraphOnly = blocks.every((block) => block.type.name === "paragraph");
  if (proposal.kind === "insert" && paragraphOnly) {
    const wrap = doc.createElement("span");
    wrap.className = `${GHOST_PROSE} scene-ghost-prose rounded-[var(--radius-sm)] bg-area-writing/5 px-1 py-0.5`;
    wrap.setAttribute("data-testid", "sink-ghost");
    wrap.setAttribute("contenteditable", "false");
    if (blocks.length > 1) {
      // Preview-only (acceptance bytes unchanged), preview == accept
      // shaping (spec 8.3/8.4): acceptance splices the answer open-slice
      // (1,1), so the FIRST paragraph merges inline into the caret's
      // paragraph and the LAST merges inline into the suffix paragraph
      // ("Zwei.Nebel" in one paragraph) — the preview must end the same
      // way or the suffix falls onto its own line. So: first block
      // inline at the caret; interior blocks as block <p>s with the
      // prose gap (never the collapsed <br> a single-paragraph hard
      // break uses); the last block unwrapped inline like the first,
      // preceded by an empty block spacer carrying the paragraph gap
      // the accepted adjacent paragraphs carry. A lone paragraph keeps
      // the inline join below.
      wrap.className += " [&_p]:mt-6";
      blocks.forEach((block, index) => {
        if (index === 0) {
          serializer.serializeFragment(block.content, { document: doc }, wrap);
        } else if (index === blocks.length - 1) {
          const gap = doc.createElement("div");
          gap.className = "mt-6 h-0";
          gap.setAttribute("data-sink-ghost-gap", "");
          gap.setAttribute("aria-hidden", "true");
          wrap.appendChild(gap);
          serializer.serializeFragment(block.content, { document: doc }, wrap);
        } else {
          wrap.appendChild(serializer.serializeNode(block, { document: doc }));
        }
      });
      return wrap;
    }
    blocks.forEach((block) => {
      serializer.serializeFragment(block.content, { document: doc }, wrap);
    });
    return wrap;
  }
  const wrap = doc.createElement("div");
  wrap.className =
    `${GHOST_PROSE} scene-ghost-prose rounded-[var(--radius-sm)] bg-area-writing/5 px-2 py-0.5 [&_p+p]:mt-6` +
    (proposal.kind === "replace" ? " border-l-2 border-area-writing/50 pl-2" : "");
  wrap.setAttribute("data-testid", "sink-ghost");
  wrap.setAttribute("contenteditable", "false");
  for (const block of blocks) {
    wrap.appendChild(serializer.serializeNode(block, { document: doc }));
  }
  return wrap;
}


/** The decoration set one standing proposal asks for on the current
 *  document: the ghost widget at the anchor's start, plus the strike over
 *  a replace's range. Out-of-document anchors draw nothing — a stale
 *  capture must never throw into the view. */
function sinkDecorations(proposal: SinkProposal, doc: Node): DecorationSet {
  const size = doc.content.size;
  if (proposal.from < 0 || proposal.to < proposal.from || proposal.to > size) {
    return DecorationSet.empty;
  }
  const decos: Decoration[] = [
    Decoration.widget(proposal.from, (view) => buildSinkGhostDOM(view, proposal), {
      key: sinkProposalKey(proposal) ?? "",
      stopEvent: () => true,
      ignoreMutation: true,
    }),
  ];
  if (proposal.kind === "replace" && proposal.to > proposal.from) {
    decos.push(Decoration.inline(proposal.from, proposal.to, { class: "sink-struck" }));
  }
  return DecorationSet.create(doc, decos);
}


/** Acceptance (spec 8.4): ONE raw ProseMirror transaction splices the
 *  parsed answer at the captured anchor and rides onChange like typing.
 *  Paragraph edges open the slice (depth 1,1) so the edge paragraphs merge
 *  inline (tile 3); a list/thematic-break answer edge first splits the
 *  anchor's inner blocks inside the SAME transaction, then replaces the
 *  resulting range — still one history event. `closeHistory` rides every
 *  accept: prosemirror-history would otherwise merge an accept landing
 *  <500 ms after adjacent typing into the typing's undo step. The
 *  selection collapses at the inserted content's end (the changed range's
 *  end, snapped into its text block) inside the same transaction. */
export function buildSinkAccept(editor: Editor, proposal: SinkProposal): Transaction {
  const { schema, doc } = editor.state;
  const { from, to } = proposal;
  const size = doc.content.size;
  if (from < 0 || to < from || to > size) {
    throw new RangeError(`sink anchor ${from}:${to} outside document of size ${size}`);
  }
  const tr = editor.state.tr;
  const blocks = sinkBlocks(schema, proposal.text);
  const emptyAnswer = blocks.every(
    (block) => block.type.name === "paragraph" && block.content.size === 0,
  );
  if (!emptyAnswer) {
    const opensAt = (block: Node | undefined): number =>
      block !== undefined && block.type.name === "paragraph" ? 1 : 0;
    const slice = new Slice(
      Fragment.from(blocks),
      opensAt(blocks[0]),
      opensAt(blocks[blocks.length - 1]),
    );
    const blockEdge = opensAt(blocks[0]) === 0 || opensAt(blocks[blocks.length - 1]) === 0;
    // The split path can strand the suffix remainder as a new paragraph
    // beginning with whitespace (a mid-paragraph partial replace whose
    // remainder starts with a space): reparsing would trim that run, so
    // the accepted bytes would not be round-trip stable. When (and only
    // when) the remainder after the anchor begins with spaces/tabs, the
    // same transaction deletes exactly that leading run at the suffix
    // paragraph the splice created — paragraph-initial whitespace is
    // invisible, and no other paragraph is touched.
    const $end = doc.resolve(to);
    let leadRun = 0;
    if ($end.depth > 0) {
      const remainder = $end.parent.textBetween($end.parentOffset, $end.parent.content.size);
      while (
        leadRun < remainder.length &&
        (remainder.charCodeAt(leadRun) === 32 || remainder.charCodeAt(leadRun) === 9)
      ) {
        leadRun += 1;
      }
    }
    if (blockEdge) {
      // Document-level endpoints (from == 0 / to == size — Select All,
      // or a selection touching either boundary) are already block
      // boundaries: ProseMirror rejects a split there, so each split
      // runs only at an interior position and the full captured range
      // is preserved across the skipped split(s). One split shifts
      // positions past it by 2 (close + open) — after split(to) the
      // mapped end already carries its shift, after split(from) the
      // end moves by 2 more; with neither split the range is the whole
      // document as-is.
      let mappedTo = to;
      let splitFrom = false;
      if (to > from) {
        if (to > 0 && to < size) {
          tr.split(to, 1);
          mappedTo = tr.mapping.map(to);
        }
        if (from > 0 && from < size) {
          tr.split(from, 1);
          splitFrom = true;
        }
        tr.replace(from, mappedTo + (splitFrom ? 2 : 0), slice);
      } else {
        if (from > 0 && from < size) {
          tr.split(from, 1);
        }
        tr.replace(from, from, slice);
      }
    } else {
      tr.replace(from, to, slice);
    }
    if (blockEdge && leadRun > 0) {
      const changed = tr.changedRange();
      if (changed !== null) {
        let suffixStart: number | null = null;
        tr.doc.nodesBetween(changed.to, tr.doc.content.size, (node, pos) => {
          if (suffixStart !== null) return false;
          if (node.isTextblock) suffixStart = pos + 1;
          return suffixStart === null;
        });
        if (suffixStart !== null && suffixStart <= changed.to) {
          tr.delete(suffixStart, suffixStart + leadRun);
        }
      }
    }
  }
  const end = tr.changedRange()?.to ?? from;
  tr.setSelection(TextSelection.create(tr.doc, Math.min(end, tr.doc.content.size)));
  closeHistory(tr);
  return tr;
}


/** The sink preview plugin — one instance shared by every editor (the
 *  plugin STATE is per-editor): the proposal arrives by meta, the
 *  decorations auto-clear on any docChanged transaction so no ghost ever
 *  stands at stale positions against a changed document. */
export const sinkExtension = Extension.create({
  name: "sinkProposal",
  addProseMirrorPlugins() {
    return [
      new Plugin<SinkPluginState>({
        key: SINK_PROPOSAL,
        state: {
          init: () => EMPTY_SINK,
          apply(tr, old) {
            if (tr.docChanged) return EMPTY_SINK;
            const meta = tr.getMeta(SINK_PROPOSAL) as SinkProposal | null | undefined;
            if (meta === undefined) return old;
            if (meta === null) return EMPTY_SINK;
            return { proposal: meta, decorations: sinkDecorations(meta, tr.doc) };
          },
        },
        props: {
          decorations(state) {
            return SINK_PROPOSAL.getState(state)?.decorations ?? DecorationSet.empty;
          },
        },
      }),
    ];
  },
});


/** The prose's scroll region: the nearest ancestor that scrolls — the
 *  workspace stage's overflow-y-auto column — falling back to the prose
 *  element itself when nothing up the tree scrolls. */
export function proseScrollRegion(dom: HTMLElement): HTMLElement {
  let node: HTMLElement | null = dom;
  while (node !== null) {
    const overflowY = getComputedStyle(node).overflowY;
    if (overflowY === "auto" || overflowY === "scroll") return node;
    node = node.parentElement;
  }
  return dom;
}


/** The floating bar's twin seat, read from the proposal instead of the
 *  selection (spec 8.3): the bar hangs directly beneath the ghost span's
 *  end — for an insert that is the caret's line, for a replace the struck
 *  range's foot. Null outside the prose's scroll region, or when the
 *  measured face would overflow the region's bottom. */
export function sinkGhostAnchor(
  instance: Editor,
  proposal: SinkProposal,
  barHeight: number | null,
): { bottom: number; midX: number } | null {
  try {
    const start = instance.view.coordsAtPos(proposal.from);
    const end = instance.view.coordsAtPos(proposal.to);
    const top = Math.min(start.top, end.top);
    const bottom = Math.max(start.bottom, end.bottom);
    const region = proseScrollRegion(instance.view.dom);
    const bounds = region.getBoundingClientRect();
    if (bottom < bounds.top || top > bounds.bottom) return null;
    if (barHeight !== null && bottom + BAR_GAP + barHeight > bounds.bottom) return null;
    return { bottom, midX: (start.left + end.right) / 2 };
  } catch {
    return null;
  }
}


/** The creation-focus guard (spec 8.6/R3, spec 8.7/R9): door-click focuses
 *  the prose on the desktop, but while a mobile panel stands the editor is
 *  inert beneath the drawer — focusing there would steal the floor from
 *  the drawer the writer is looking at. Blocked also when focus stands
 *  inside the mobile dock dialog itself. */
export function sinkCreationFocusBlocked(instance: Editor): boolean {
  if (instance.view.dom.closest("[inert]") !== null) return true;
  const active = document.activeElement;
  return (
    active instanceof HTMLElement &&
    active.closest('#workspace-dock-panel[role="dialog"]') !== null
  );
}
