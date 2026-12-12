/**
 * The prose sink's pure state (stage 2, spec 8.2/8.7): the frozen anchor a
 * door click captures from the live editor, and the enumerated doors
 * predicate. No editor, no React — the page hook (workspace.ts) owns the
 * standing proposal; this module owns only the identity it binds and the
 * lock that enables the two drawn doors.
 */

/** The two drawn doors: at the caret, or over the selection. */
export type SinkKind = "insert" | "replace";

/** The document a proposal belongs to, frozen at door-click: the scene,
 *  the page's document epoch (a same-scene split-undo bumps it), and the
 *  novel. A proposal whose identity stops matching the live document is
 *  never rendered or accepted (spec 8.5.3). */
export interface SinkIdentity {
  sceneId: string;
  epoch: string;
  novelId: string;
}

/** The captured range inside its identity: insert freezes a caret
 *  (from == to == anchor == head); replace freezes the selection's both
 *  ends AND its original direction (anchor/head), so a backward
 *  selection (anchor > head) is restored backward, never flipped. */
export interface SinkAnchor extends SinkIdentity {
  from: number;
  to: number;
  anchor: number;
  head: number;
}

/** A standing proposal: the frozen anchor plus the door and the finished
 *  answer's own text, bound at the click — nothing later re-reads the
 *  dock or the transcript into it (spec 8.2.3). */
export interface SinkProposal extends SinkAnchor {
  kind: SinkKind;
  text: string;
}

/** Freeze the live selection inside its identity (spec 8.2.3): insert
 *  collapses to the caret — the selection's head, from == to == anchor
 *  == head, even while prose is selected; replace freezes the full
 *  range with its original anchor/head direction. The anchor fallback
 *  (selection.from) only serves selection-shaped stubs that carry no
 *  anchor; a real ProseMirror TextSelection always has one. */
export function captureAnchor(
  selection: { from: number; to: number; head: number; anchor?: number },
  identity: SinkIdentity,
  kind: SinkKind,
): SinkAnchor {
  const anchor = selection.anchor ?? selection.from;
  return {
    sceneId: identity.sceneId,
    epoch: identity.epoch,
    novelId: identity.novelId,
    from: kind === "insert" ? selection.head : selection.from,
    to: kind === "insert" ? selection.head : selection.to,
    anchor: kind === "insert" ? selection.head : anchor,
    head: selection.head,
  };
}

/** The doors predicate's page-knowable inputs (spec 8.7). The mobile
 *  drawer's inert is deliberately not one: the editor beneath the drawer
 *  is inert but editable, and reading inert as locked would disable the
 *  doors on mobile (ruling R9). */
export interface SinkDoorsInput {
  hasEditor: boolean;
  editable: boolean;
  splitLocked: boolean;
  zenBusy: boolean;
  selectionEmpty: boolean;
}

/** The two doors' faces: insert needs a live editable editor outside both
 *  locks; replace additionally needs a non-empty selection (tile 5). */
export interface SinkDoors {
  canInsert: boolean;
  canReplace: boolean;
}

export function sinkDoorsEnabled(input: SinkDoorsInput): SinkDoors {
  const canInsert =
    input.hasEditor && input.editable && !input.splitLocked && !input.zenBusy;
  return { canInsert, canReplace: canInsert && !input.selectionEmpty };
}