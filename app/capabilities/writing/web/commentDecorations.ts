/**
 * The comment-anchor decorations, split out beside the zen/sink plugins:
 * inline spans at the checked offsets for `current`/`shifted` anchors
 * only -- `stale` and `ambiguous` draw nothing (no checked position
 * exists; the panel badge is their face, never a guess), and a
 * scene-level comment draws nothing either.
 *
 * Modelled on the zen focus plugin (zenFocus.ts): anchors arrive by
 * meta transaction (the page's comments query), and the decorations
 * recompute against the live document's own anchor index on every
 * doc change and anchor sync -- one extension set for the editor's
 * life, never a rebuild that would drop the caret. A span runs over
 * consecutive text characters only: hard breaks and block separators
 * split it, so a decoration never wraps a break or a block token.
 */

import { Extension } from "@tiptap/core";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import { Decoration, DecorationSet } from "@tiptap/pm/view";

import { buildAnchorIndex, type AnchorIndex } from "./anchorMap";

/** One anchor as the plugin draws it: checked normal-form offsets in
 *  the latest checked text, and the resolver's verdict. */
export interface CommentAnchorInput {
  id: string;
  anchorState: string | null;
  checkedStartN: number | null;
  checkedEndN: number | null;
}

/** The plugin's meta key -- the anchors sync transaction's own door. */
export const COMMENT_ANCHORS = new PluginKey("commentAnchors");

interface CommentAnchorsPluginState {
  anchors: CommentAnchorInput[];
  decorations: DecorationSet;
}

const EMPTY_ANCHORS: CommentAnchorsPluginState = {
  anchors: [],
  decorations: DecorationSet.empty,
};

/** The decorations the anchors ask for on one index: checked offsets
 *  only, for `current`/`shifted` only, split at every non-text char. */
export function commentDecorations(
  anchors: readonly CommentAnchorInput[],
  index: AnchorIndex,
): Decoration[] {
  const decos: Decoration[] = [];
  for (const anchor of anchors) {
    if (anchor.anchorState !== "current" && anchor.anchorState !== "shifted") continue;
    const { checkedStartN, checkedEndN } = anchor;
    if (checkedStartN === null || checkedEndN === null) continue;
    const start = Math.max(0, Math.min(checkedStartN, index.normalLength));
    const end = Math.max(start, Math.min(checkedEndN, index.normalLength));
    let runFrom: number | null = null;
    let runEnd = -1;
    const flush = () => {
      if (runFrom === null) return;
      decos.push(
        Decoration.inline(runFrom, runEnd, {
          class: "scene-comment-anchor",
          "data-testid": "comment-decoration",
          "data-comment-id": anchor.id,
        }),
      );
      runFrom = null;
      runEnd = -1;
    };
    for (let at = start; at < end; at += 1) {
      const pos = index.editorPosOfChar[at];
      const len = index.editorLengthOfChar[at] ?? 1;
      // Runs continue at the previous character's editor END (an astral
      // character holds two editor units), never mid-surrogate.
      if (index.isTextChar[at] && pos != null && (runFrom === null || pos === runEnd)) {
        if (runFrom === null) runFrom = pos;
        runEnd = pos + len;
      } else {
        flush();
        if (index.isTextChar[at] && pos != null) {
          runFrom = pos;
          runEnd = pos + len;
        }
      }
    }
    flush();
  }
  return decos;
}

/** The anchors plugin -- one instance shared by every editor (the plugin
 *  STATE is per-editor); the anchors ride meta, the decorations follow
 *  the document. Doc JSON and Node share the walk: the index builder
 *  reads JSON, `doc.toJSON()` is its input on each recompute. */
export const commentAnchorsExtension = Extension.create({
  name: "commentAnchors",
  addProseMirrorPlugins() {
    return [
      new Plugin<CommentAnchorsPluginState>({
        key: COMMENT_ANCHORS,
        state: {
          init: () => EMPTY_ANCHORS,
          apply(tr, old) {
            const meta = tr.getMeta(COMMENT_ANCHORS) as CommentAnchorInput[] | undefined;
            if (meta === undefined && !tr.docChanged) return old;
            const anchors = meta ?? old.anchors;
            if (anchors.length === 0) return EMPTY_ANCHORS;
            const index = buildAnchorIndex(tr.doc.toJSON());
            return {
              anchors,
              decorations: DecorationSet.create(tr.doc, commentDecorations(anchors, index)),
            };
          },
        },
        props: {
          decorations(state) {
            return COMMENT_ANCHORS.getState(state)?.decorations ?? DecorationSet.empty;
          },
        },
      }),
    ];
  },
});

/** The anchors snapshot's stable identity -- the sync effect's dedupe
 *  in one, so a re-render never spams the document with transactions. */
export function commentAnchorsKey(anchors: readonly CommentAnchorInput[]): string {
  return JSON.stringify(
    anchors.map((a) => [a.id, a.anchorState, a.checkedStartN, a.checkedEndN]),
  );
}

