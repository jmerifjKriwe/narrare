/**
 * The scene editor (W4 Task 12; scene-prose/2 from #1025) — the TipTap
 * surface over the scene body. The body is canonical `scene-prose/2` text:
 * paragraphs separated by a blank line, a single newline as a hard break,
 * emphasis, strong emphasis, thematic breaks and bullet/ordered lists. The
 * shared content module
 * owns both directions — initialization parses canonical text into the
 * editor document, and every update serializes that document with the same
 * deterministic serializer the import, word count and prompt paths use. An
 * unchanged document therefore emits identical bytes and schedules no
 * phantom save.
 *
 * The extension set is the StarterKit pared to the profile: document,
 * paragraph, text, hard break, bold, italic, horizontal rule, lists
 * (bullet, ordered and their list item) and undo/redo. Headings,
 * blockquotes, links, code, images and tables stay disabled; a formatting
 * shortcut that created a node the storage cannot carry would be a false
 * affordance. The toolbar is that affordance's keyboard-reachable face.
 *
 * Content initializes once per scene (`sceneDocFromText`); the page keys this
 * component by scene id, so a switch remounts with the new body and a save's
 * cache refetch never resets a live caret. Every edit emits the whole body
 * as canonical text through `onChange` — the page's autosave owns the wire.
 *
 * Paste and drop run through the same profile (`sceneClipboard`): plain text
 * is parsed as canonical Markdown, rich HTML whose only formatting the
 * profile supports (marks and lists) keeps ProseMirror's slice, and anything
 * else degrades deterministically with a visible, dismissible report.
 *
 * The editable element is a real labelled textbox: @tiptap/core injects
 * role="textbox" in createView, but the React binding re-props the view from
 * the raw editorProps, so the explicit role/aria-multiline/aria-label keep
 * the name valid (axe computes „generic" for the roleless div and flags
 * aria-prohibited-attr while the editor is empty — the MarkdownEditor's own
 * lesson). The drop cap and the editorial face ride globals.css's
 * `.workspace-prose-live` rules, the read-only mark inherited unchanged.
 *
 * The ghost layer (W4 Task 16, design G4): the continuation's proposal
 * stands at the scene tail, NEVER inside the document — the textbox holds
 * the scene's own words until Tab accepts. Three faces: KACHEL 7's
 * streaming chrome (the pulsing „Narratrix schreibt …" chip, the block cursor),
 * the light draft's pending preview (italic, the writing area's ink, the
 * [Tab] keycap pill at the seat, [Mod+Enter] when the caret is in a list) and
 * KACHEL 8's corrected error face (the Grund chip, the calm title, the
 * reassurance, Erneut versuchen / Verwerfen). The
 * keyboard contract is the ghost's own: Tab accepts at the prose's seat — the
 * empty selection at the end of the last top-level paragraph — Esc dismisses
 * in the CAPTURE phase while the prose has the floor; Mod+Enter
 * (Cmd+Enter on macOS, Ctrl+Enter elsewhere) accepts from anywhere in the prose. A
 * foreground dialog, drawer or guard stands that contract down (#1012):
 * its own keyboard owns the press, and the ghost waits for the next one.
 * The ghost's voice is a visually-hidden live region that stands empty at
 * mount and changes at each transition: the stream's start speaks the
 * writing voice (#900), the arrival speaks at streaming→pending. A live
 * region announces changes, never its initial content, so the region
 * stands empty until a transition — neither the preview nor the streaming
 * chip wears a role.
 * Acceptance inserts the proposal's normalized text at the tail and emits
 * the joined body through onChange: the autosave chain owns the write (and
 * its invalidation family), exactly as a typed edit does. The pending
 * preview draws the SAME parsed profile the insertion carries; the streaming
 * preview is the tolerant plain projection, so a model that emits Markdown
 * never leaks a raw marker into the prose.
 *
 * The draft's area-writing/70 ink fails the axe AA floor on both themes
 * (~3.2:1 light, ~3.9:1 dark on the paper); the ink rides full strength
 * (6.1:1 / 6.6:1) and the /5 wash carries the softness — the amber pill's
 * own discipline (Task 12): the identity stays, the floor is kept.
 *
 * The zen focus dimming (W4 Task 18, D6): a decoration plugin dims the
 * prose outside the caret's paragraph (Absatz-Fokus) or sentence
 * (Satz-Fokus); Normal dims nothing. The mode arrives by meta transaction
 * from the zen surface's segment control — one extension set for the
 * editor's life, the caret never dropped by a rebuild. The dimming follows
 * every doc change and selection move; the sentence geometry is the zen
 * seam's pure splitter, the position mapping the document's own (a hard
 * break is whitespace to the splitter, never a decoratable span).
 *
 * The prose sink's standing proposal (stage 2, spec 8.3/8.4): page-owned
 * state rendered as a doc-untouched widget decoration (auto-cleared on any
 * edit) plus a React accept/reject bar sibling outside the textbox, seated
 * beneath the ghost. Esc rejects exactly (dismiss + selection restore);
 * Tab, Mod+Enter and the bar accept through one raw open-slice transaction
 * (buildSinkAccept below) riding the same onChange path as typing. The
 * ghost's voice pattern carries the sink's transitions too: a hidden live
 * region, empty at mount, speaks standing/accepted/rejected.
 *
 * The editable seam (the Codacy swap-window fix): the page's zen transition
 * (flush → invalidate → refetch → swap) locks the live prose through the
 * `editable` prop — TipTap's setEditable, no update emission, no remount —
 * so keystrokes in the window cannot die with the unmount; the ghost's Tab
 * acceptance waits with the lock.
 *
 * The confirmed split (the scene-prose/2 change): `## ` at the start of an
 * empty top-level paragraph, Mod-Shift-Enter, or the scene row's menu opens
 * the non-modal panel under the prose. The accelerator is a
 * `handleTextInput` prop, so a paste or drop can never open it; the panel's
 * open state stands the ghost down on Esc, and the prose locks while it
 * stands (the slices were cut at open). Nothing is written until confirm,
 * and Cancel leaves the typed marker as literal text.
 *
 * The floating formatting control (the drafting round's port, D1–D6): the
 * bar floats above the selection while the prose is editable and the
 * selection is non-empty — placement A, the archived drafts' answer — and
 * hides at an empty caret, under a lock, and in zen (`showControl=false`,
 * the room's drafts draw no formatting; the owner decided shortcuts only).
 * Its two toggles carry the drafted keycaps and the keyboard-focus tooltip
 * (row 7), pressed faces on the primary pair (D3). The lists wave's static
 * row keeps the block commands under its own catalog name (row 11), so the
 * two bars never share a name. The confirmed split's lock shows the
 * read-only note where the states sheet draws it, instead of the chrome
 * (D6) — a scene lock's face, never the zen swap's transient one. The
 * ghost's pending preview wears the drafted faces (D4) scoped by
 * `scene-ghost-prose`, so the accepted prose keeps its own.
 *
 * The sink plugin, the zen-focus plugin and the ghost faces live in
 * sinkPlugin.ts, zenFocus.ts and ghostFaces.tsx (split out along those
 * seams); this module keeps the extension assembly and the component.
 */

import { EditorContent, useEditor, useEditorState } from "@tiptap/react";
import type { Editor, JSONContent } from "@tiptap/core";
import type { Node as PMNode } from "@tiptap/pm/model";
import { TextSelection, type Transaction } from "@tiptap/pm/state";
import type { EditorState } from "@tiptap/pm/state";
import StarterKit from "@tiptap/starter-kit";
import { Toolbar } from "react-aria-components";
import { useCallback, useEffect, useLayoutEffect, useReducer, useRef, useState } from "react";
import { type MessageKey, useTranslation } from "@shell/lib/i18n";
import { Icon } from "@shell/ui/icons";
import { sceneDocFromText, sceneTextFromDoc } from "./sceneDoc";
import { inspectClipboard, type ClipboardPayload } from "./sceneClipboard";
import {
  isSplitAcceleratorInput,
  modShortcutKey,
  SceneSplitPanel,
  splitAfter,
  splitDraftFromEditor,
  splitShortcutLabel,
  type SceneSplitDraft,
  type SceneSplitRequest,
  type SceneSplitSource,
} from "./SceneSplit";
import {
  takeEditorFocus,
  type Continuation,
  type SinkController,
  type ZenFocusMode,
} from "./workspace";
import type { SinkProposal } from "./chat/chatSinkState";
import {
  BAR_GAP,
  SINK_PROPOSAL,
  buildSinkAccept,
  proseScrollRegion,
  sinkCreationFocusBlocked,
  sinkExtension,
  sinkGhostAnchor,
  sinkProposalKey,
} from "./sinkPlugin";
import { ZEN_FOCUS, zenFocusExtension } from "./zenFocus";
import { buildAnchorIndex, editorSelectionToNormal } from "./anchorMap";
import {
  COMMENT_ANCHORS,
  commentAnchorsExtension,
  commentAnchorsKey,
  type CommentAnchorInput,
} from "./commentDecorations";

export type { CommentAnchorInput };

/** The selection a comment action lifts to the page: plain quote and
 *  surrounding context -- identity never travels as editor offsets. */
export interface CommentSelectionText {
  quote: string;
  contextBefore: string;
  contextAfter: string;
}
import { FOCUS, GhostError, GhostPending, GhostStreaming, SERIF } from "./ghostFaces";
import { REWRITE_INSTRUCTION_MAX_LENGTH } from "./proposals";
import type { RewriteOutcome, RewriteRequest, RewriteTone } from "./proposals";

export type { RewriteOutcome, RewriteRequest, RewriteTone } from "./proposals";

export { buildSinkAccept, sinkCreationFocusBlocked } from "./sinkPlugin";


/** The report's construct labels — every profile degradation the clipboard
 *  can produce, in the reader's language. */
const CONSTRUCT_LABELS: Readonly<Record<string, MessageKey>> = {
  blockquote: "writing.workspace.editor.pasteConstruct.blockquote",
  code: "writing.workspace.editor.pasteConstruct.code",
  code_block: "writing.workspace.editor.pasteConstruct.code_block",
  file: "writing.workspace.editor.pasteConstruct.file",
  heading: "writing.workspace.editor.pasteConstruct.heading",
  image: "writing.workspace.editor.pasteConstruct.image",
  link: "writing.workspace.editor.pasteConstruct.link",
  raw_html: "writing.workspace.editor.pasteConstruct.raw_html",
  table: "writing.workspace.editor.pasteConstruct.table",
};


/** The Tab seat: an empty selection at the end of the last top-level
 *  paragraph. Anywhere else Tab keeps its own meaning — inside a list item it
 *  is the list's indent key, so the ghost must not steal it. */
export function ghostTabAccepts(state: EditorState): boolean {
  const { selection } = state;
  if (!selection.empty) return false;
  const { $from } = selection;
  if ($from.depth !== 1 || $from.parent.type.name !== "paragraph") return false;
  return $from.index(0) === state.doc.childCount - 1 && $from.pos === $from.end();
}


/** The floating control's seat (D1 — placement A): the selection's viewport
 *  rectangle read from the live view, the bar's anchor above it. Null when
 *  the selection is empty (the bar hides), when the view cannot answer yet,
 *  when the selection has left the prose's scroll region, or when the bar's
 *  full rendered face (seat − gap − measured height) would sit above the
 *  region's top — a seat 5px below the bounds passes the top check alone
 *  while the whole toolbar renders over the chrome above the prose. A
 *  not-yet-measured height lets the seat check stand in; the mounted bar
 *  measures itself and the next seat run carries the real face. */
function selectionAnchor(
  instance: Editor,
  barHeight: number | null,
): { top: number; bottom: number; midX: number } | null {
  const { from, to } = instance.state.selection;
  if (from === to) return null;
  try {
    const start = instance.view.coordsAtPos(from);
    const end = instance.view.coordsAtPos(to);
    const top = Math.min(start.top, end.top);
    const bottom = Math.max(start.bottom, end.bottom);
    const region = proseScrollRegion(instance.view.dom);
    const bounds = region.getBoundingClientRect();
    if (top < bounds.top || top > bounds.bottom) return null;
    if (barHeight !== null && top - BAR_GAP - barHeight < bounds.top) return null;
    return { top, bottom, midX: (start.left + end.right) / 2 };
  } catch {
    return null;
  }
}


/** The rewrite popover's seat (the archive's top-full, flipped at the edge):
 *  below the selection's last line while the whole face fits the viewport;
 *  near the bottom edge it tips above the bar — its bottom edge ends a gap
 *  above the bar's top edge (bar top = anchorTop − BAR_GAP − barHeight), so
 *  the bar's own buttons stay uncovered: the popover rides z-40 over the
 *  bar's z-30 only while it stands below, never across it. */
export function rewritePopoverTop(args: {
  anchorTop: number;
  anchorBottom: number;
  barHeight: number;
  popoverHeight: number;
  viewportHeight: number;
}): number {
  const below = args.anchorBottom + BAR_GAP + 10;
  if (below + args.popoverHeight <= args.viewportHeight - 8) return below;
  // Neither seat fits (short viewport, tall popover): clamp at the top
  // margin instead of going negative — the popover's own max-height +
  // scroll carries the rest (its className), so nothing sits offscreen.
  return Math.max(8, args.anchorTop - BAR_GAP - args.barHeight - 10 - args.popoverHeight);
}


/** Whether `pos` falls strictly inside one marked text node — a selection
 *  boundary that cuts a mark in half. Serializing the fragment would invent
 *  delimiters around it ("**red**" out of "**red fox**", "**win**" out of
 *  "**winter**"), and that invented spelling can resolve at ANOTHER place
 *  in the body, so the create door refuses it client-side instead of
 *  sending a passage the server will happily match at the wrong spot.
 *  Whole-node boundaries (offset 0 or at the node's end) and unmarked text
 *  pass: the mark then starts or ends exactly with the selection. */
function cutsMarkedText(doc: PMNode, pos: number): boolean {
  const $pos = doc.resolve(pos);
  if (!$pos.parent.isTextblock) return false;
  let offset = pos - $pos.start();
  for (let index = 0; index < $pos.parent.childCount; index += 1) {
    const child = $pos.parent.child(index);
    if (offset > 0 && offset < child.nodeSize) {
      return child.isText && child.marks.length > 0;
    }
    offset -= child.nodeSize;
  }
  return false;
}

/** The selection as canonical scene-prose/2 text — the slice serialized
 *  through the document's own serializer, so the passage the create door
 *  sends is byte-identical to the scene body's own spelling of it (the
 *  split draft's serializeBlocks discipline). A selection that cuts a
 *  mark in half is refused below ("") before it serializes: the invented
 *  delimiters around the fragment could resolve at another place in the
 *  body, which no server-side check on the plain passage can catch. */
function canonicalSelectionText(instance: Editor): string {
  const { from, to } = instance.state.selection;
  if (from === to) return "";
  if (cutsMarkedText(instance.state.doc, from) || cutsMarkedText(instance.state.doc, to)) {
    return "";
  }
  const sliced = instance.state.doc.slice(from, to).content.toJSON();
  if (sliced.length === 0) return "";
  // A slice cut inside one paragraph carries bare inline nodes (text,
  // hardBreak) with no block around them — the document serializer reads
  // blocks only, so wrap each inline run in its paragraph first. Block
  // nodes (whole paragraphs, lists, rules) pass through untouched.
  const content: JSONContent[] = [];
  let inlineRun: JSONContent[] = [];
  const flushRun = () => {
    if (inlineRun.length === 0) return;
    content.push({ type: "paragraph", content: inlineRun });
    inlineRun = [];
  };
  for (const node of sliced) {
    if (node.type === "text" || node.type === "hardBreak") inlineRun.push(node);
    else {
      flushRun();
      content.push(node);
    }
  }
  flushRun();
  // Unknown blocks refuse honestly instead of serializing to a silently
  // wrong passage: a slice cut inside a list item surfaces as a bare
  // listItem — or, flattened, from inside one — neither of which spells a
  // passage the server can resolve to the body's own text, so the door
  // stays shut (the whole-list slice, a real bulletList block, passes).
  const KNOWN_BLOCKS = new Set(["paragraph", "bulletList", "orderedList", "horizontalRule"]);
  if (content.some((node) => !KNOWN_BLOCKS.has(node.type ?? ""))) return "";
  const hasListBlock = content.some(
    (node) => node.type === "bulletList" || node.type === "orderedList",
  );
  if (!hasListBlock) {
    const $from = instance.state.doc.resolve(from);
    for (let depth = 0; depth <= $from.depth; depth += 1) {
      if ($from.node(depth)?.type.name === "listItem") return "";
    }
  }
  return sceneTextFromDoc({ type: "doc", content });
}


/** The scene profile: the StarterKit pared to its nodes and marks.
 *  Document, paragraph, text, hardBreak, bold, italic, horizontalRule, the
 *  bullet/ordered list pair with its listItem, and undoRedo stay; headings,
 *  quotes, links, code, images and tables are absent from the schema, so a
 *  paste cannot smuggle them in. The zen focus plugin rides along at rest
 *  (mode „normal", no decorations) — one extension set for the component's
 *  life, the mode arrives by meta transaction, never by a rebuild that would
 *  drop the caret. */
const PROSE_EXTENSIONS = [
  StarterKit.configure({
    blockquote: false,
    code: false,
    codeBlock: false,
    dropcursor: false,
    gapcursor: false,
    heading: false,
    link: false,
    strike: false,
    trailingNode: false,
    underline: false,
  }),
  zenFocusExtension,
  sinkExtension,
  commentAnchorsExtension,
];


/** One write for the live editor's editability: the view's contenteditable and
 *  the textbox's accessible read-only state flip together, so no focus or
 *  assistive query can see the two disagree. ARIA's default for a textbox is
 *  not read-only: the attribute is written only for the lock and removed for
 *  the editable face, never "false". Both the effect and the split close's
 *  early lift go through here — one source of truth. */
function applyEditability(instance: Editor, editable: boolean): void {
  if (editable) instance.view.dom.removeAttribute("aria-readonly");
  else instance.view.dom.setAttribute("aria-readonly", "true");
  if (instance.isEditable !== editable) instance.setEditable(editable, false);
}


export function SceneEditor({
  body,
  onChange,
  label,
  onReady,
  continuation,
  sink,
  overlayOpen = false,
  focus,
  autoFocus,
  editable = true,
  showControl = true,
  language = null,
  onSplit,
  splitRequest,
  onSplitPanel,
  onRewrite,
  commentAnchors,
  onCommentSelection,
}: {
  /** The scene's plain body — initializes the document once (mount-only). */
  body: string;
  /** Every edit, the whole document as plain prose. */
  onChange: (body: string) => void;
  /** The textbox's accessible name. */
  label: string;
  /** The live instance, once mounted (null before and after) — kept in a
   *  ref here so a fresh closure per render cannot remount the editor. */
  onReady?: (editor: Editor | null) => void;
  /** The continuation's state (the page's hook) — the ghost layer renders
   *  its faces and owns the keyboard contract; absent, the prose stands
   *  alone (the read-only faces, the tests of the editor itself). */
  continuation?: Continuation;
  /** The prose sink's page-owned controller (stage 2, spec 8.3) — the
   *  standing proposal renders as a doc-untouched ghost plus its bar;
   *  absent (zen), the prose stands alone. Active-only is the page's
   *  derivation, never re-checked here. */
  sink?: SinkController;
  /** A foreground modal, drawer or other overlay owns the keyboard (the
   *  page's overlay state, the leave guard included): the ghost's
   *  capture-phase Esc stands down so the overlay answers first; the next
   *  press is the ghost's own (#1012). */
  overlayOpen?: boolean;
  /** The zen focus preset (W4 Task 18) — the dimming the plugin draws.
   *  Absent or „normal": the prose stands at full strength, the workspace's
   *  own face. The mode rides a meta transaction, never an editor rebuild. */
  focus?: ZenFocusMode;
  /** Focus the prose tail once the editor mounts — the zen entry's seat
   *  (the writer lands where the writing continues). */
  autoFocus?: boolean;
  /** The zen swap window's lock (the Codacy fix): false makes the LIVE
   *  prose non-editable — TipTap's own editability, contenteditable flipped,
   *  ProseMirror gating the edit events — so keystrokes in the transition
   *  window (flush → invalidate → refetch → swap) cannot die with the
   *  unmount. The lock lifts on the same instance, never a remount; the
   *  ghost's Tab acceptance waits with it. Default true: the writing face. */
  editable?: boolean;
  /** The formatting chrome's door (commit 3): the floating control, the
   *  static block row and the locked scene's read-only note all render only
   *  under it. Zen passes false — the room's drafts draw no formatting, the
   *  shortcuts stay with the prose. Default true: the workspace face. */
  showControl?: boolean;
  /** The manuscript's language tag, carried on the ProseMirror element so
   *  the prose reads (and is spoken) in its own language. `globals.css`'s
   *  `:lang()` rules pick the faces; absent or null, the prose keeps the
   *  interface's language. */
  language?: string | null;
  /** The page's confirmed split (spec §6.2). The editor computes the
   *  canonical slices and the title the caret yields; a `null` answer
   *  closes the panel, a message key keeps it open with the localized
   *  error. Absent, the command is not offered (the read-only faces). */
  onSplit?: (request: SceneSplitRequest) => Promise<MessageKey | null>;
  /** A menu-originated command for the page's active scene — the token
   *  makes one request one open, even across the selection remount that a
   *  row menu's inactive scene asks for. The `sceneId` lets the page hand
   *  the request only to the editor that now owns it. */
  splitRequest?: { token: number; sceneId: string };
  /** The split panel's open report (stage 2, spec 8.7): the lock is
   *  editor-internal, so the page reads it here — fired beside the
   *  splitOpenRef maintenance in openSplit/closeSplit, nothing else. */
  onSplitPanel?: (open: boolean) => void;
  /** The rewrite door (contract 2.2, Task 3): the floating bar's Rewrite
   *  entry captures the selection and asks the page to generate a proposal
   *  over it; the page flushes first and answers created / no-change /
   *  error for the popover's faces. Absent, the entry is not offered (the
   *  zen room passes no door — its bar stands down entirely). The entry
   *  rides the bar's own eligibility, sink gate included: it never
   *  competes with a standing sink proposal. */
  onRewrite?: (request: RewriteRequest) => Promise<RewriteOutcome>;
  /** The scene's comment anchors (2.4 Task 4): checked offsets the
   *  decorations plugin draws for `current`/`shifted` only. Absent,
   *  no decoration stands (the read-only faces). */
  commentAnchors?: readonly CommentAnchorInput[];
  /** The floating bar's comment action (2.4 Task 4): the selection's
   *  plain text and context, lifted at click time. Absent, the bar
   *  carries no comment door. */
  onCommentSelection?: (selection: CommentSelectionText) => void;
}) {
  const emit = useRef(onChange);
  emit.current = onChange;
  const ready = useRef(onReady);
  ready.current = onReady;
  const ghost = useRef(continuation ?? null);
  ghost.current = continuation ?? null;
  const sinkRef = useRef(sink ?? null);
  sinkRef.current = sink ?? null;
  const sinkProposal = sink?.proposal ?? null;
  // The sink's voice (spec 8.6, the ghost pattern): a hidden live region
  // empty from mount speaks standing/accepted/rejected at each transition.
  // The outcome ref carries WHICH ending a null transition was, set by the
  // accept/reject handlers before they dismiss; any other dismissal
  // (typing, scene/zen/continuation retirement) clears the words silently
  // so the next standing speaks again.
  const [sinkAnnouncement, setSinkAnnouncement] = useState("");
  const sinkOutcome = useRef<"accepted" | "rejected" | null>(null);
  const sinkAnnouncePrev = useRef<SinkProposal | null>(null);
  // The overlay flag is read at event time, not from the listener's closure:
  // a foreground menu can open between two commits, and the capture listener
  // must yield in that same turn, before a passive re-subscription exists
  // (#1135). The effect below subscribes once; this ref carries the live flag.
  const overlayOpenRef = useRef(overlayOpen);
  const phase = continuation?.phase ?? "idle";
  // The paste/drop report: construct keys, or null when there is nothing to
  // say. The editor instance rides a ref so the handlers live in the
  // editorProps object without rebuilding the editor.
  const [pasteReport, setPasteReport] = useState<string[] | null>(null);
  const editorRef = useRef<Editor | null>(null);
  // The confirmed split (spec §6.2): the draft at the caret, the one
  // request's busy/error faces, and the original body the failure path
  // re-schedules. The open flag is read at event time (the accelerator, the
  // shortcut, the ghost's Esc), like the overlay flag above.
  const [splitDraft, setSplitDraft] = useState<SceneSplitDraft | null>(null);
  const [splitBusy, setSplitBusy] = useState(false);
  const [splitError, setSplitError] = useState<MessageKey | null>(null);
  const splitOpenRef = useRef(false);
  const originalBodyRef = useRef("");
  const consumedSplitToken = useRef(0);
  const onSplitRef = useRef(onSplit);
  onSplitRef.current = onSplit;
  const splitPanel = useRef(onSplitPanel);
  splitPanel.current = onSplitPanel;
  // The panel's Escape and the ghost's capture listener must see the panel
  // as foreground: an open command owns the press, and the ghost waits.
  // The rewrite popover (contract 2.2): the selection captured at open,
  // the tone segment and the writer's words, the busy/error/no-change faces.
  // The passage is captured once — typing in the popover never rewrites it.
  const [rewriteOpen, setRewriteOpen] = useState(false);
  const [rewriteTone, setRewriteTone] = useState<RewriteTone>("neutral");
  const [rewriteInstruction, setRewriteInstruction] = useState("");
  const [rewriteBusy, setRewriteBusy] = useState(false);
  const [rewriteError, setRewriteError] = useState<MessageKey | null>(null);
  const [rewriteNoChange, setRewriteNoChange] = useState(false);
  const rewritePassageRef = useRef("");
  const rewriteFieldRef = useRef<HTMLTextAreaElement | null>(null);
  const rewriteRangeRef = useRef<{ from: number; to: number } | null>(null);
  const rewritePopoverRef = useRef<HTMLDivElement | null>(null);
  const rewriteDoorRef = useRef<HTMLButtonElement | null>(null);
  const [rewriteRefusalKey, setRewriteRefusalKey] = useState<MessageKey | null>(null);
  const [rewriteHeight, setRewriteHeight] = useState(0);
  const onRewriteRef = useRef(onRewrite);
  onRewriteRef.current = onRewrite;

  /** The popover's one reset (the ShelfQuickMenu discipline): open state,
   *  the captured passage/range and every face return to rest together —
   *  a half-reset popover would resurrect the previous selection's passage
   *  over a new one. */
  const resetRewrite = useCallback(() => {
    setRewriteOpen(false);
    setRewriteInstruction("");
    setRewriteError(null);
    setRewriteNoChange(false);
    setRewriteRefusalKey(null);
    rewritePassageRef.current = "";
    rewriteRangeRef.current = null;
  }, []);

  /** Open the popover over the standing selection. Returns false when the
   *  editor cannot take the command (the editor is absent, no page handler
   *  stands, or the split panel already owns the prose). */
  const openRewrite = useCallback((): boolean => {
    const instance = editorRef.current;
    if (instance === null || onRewriteRef.current === undefined || splitOpenRef.current) {
      return false;
    }
    const { from, to } = instance.state.selection;
    const cutsMark =
      cutsMarkedText(instance.state.doc, from) || cutsMarkedText(instance.state.doc, to);
    const passage = cutsMark ? "" : canonicalSelectionText(instance);
    rewriteRangeRef.current = { from, to };
    setRewriteTone("neutral");
    setRewriteInstruction("");
    setRewriteError(null);
    setRewriteNoChange(false);
    setRewriteBusy(false);
    if (passage.trim() === "") {
      // A selection the serializer cannot spell as a passage (unknown
      // blocks, a cut inside one list item) — or one cutting through a
      // mark — opens the honest refusal face instead of a silent door:
      // its own sentence per cause (a mark cut cannot be fixed by
      // re-selecting the same words elsewhere) and no Generate — never
      // a wrong passage sent quietly.
      rewritePassageRef.current = "";
      setRewriteRefusalKey(
        cutsMark
          ? "writing.workspace.proposals.errorMarkCut"
          : "writing.workspace.proposals.errorSelection",
      );
      setRewriteOpen(true);
      return true;
    }
    rewritePassageRef.current = passage;
    setRewriteRefusalKey(null);
    setRewriteOpen(true);
    return true;
  }, []);

  /** Close the popover; a landed generate (or Cancel/Escape/toggle) returns
   *  the caret to the prose with the selection standing. */
  function closeRewrite(returnFocus: boolean) {
    resetRewrite();
    if (!returnFocus) return;
    editorRef.current?.commands.focus();
  }

  /** One Generate, one answer: the page's outcome picks the popover's next
   *  face — created closes onto the panel, no-change stays with its honest
   *  sentence, an error key keeps the popover open on the refusal. */
  async function submitRewrite() {
    const handler = onRewriteRef.current;
    if (handler === undefined || rewriteBusy) return;
    setRewriteBusy(true);
    setRewriteError(null);
    setRewriteNoChange(false);
    try {
      const outcome = await handler({
        passage: rewritePassageRef.current,
        tone: rewriteTone,
        instruction: rewriteInstruction.trim() === "" ? null : rewriteInstruction,
      });
      if (outcome.kind === "created") closeRewrite(true);
      else if (outcome.kind === "no-change") setRewriteNoChange(true);
      else setRewriteError(outcome.messageKey);
    } catch {
      setRewriteError("writing.workspace.proposals.errorGeneric");
    } finally {
      setRewriteBusy(false);
    }
  }

  // The popover's field takes the focus at open (the split panel's own
  // door discipline): the selection stands in the document while the
  // writer words the instruction.
  useEffect(() => {
    if (rewriteOpen) rewriteFieldRef.current?.focus();
  }, [rewriteOpen]);

  // While the popover stands: an outside press closes it (the ShelfQuickMenu
  // pattern — the trigger and the popover itself are inside; a busy
  // generate in flight holds it). The listeners leave when it closes.
  useEffect(() => {
    if (!rewriteOpen) return;
    function onDown(event: MouseEvent) {
      if (rewriteBusy) return;
      const target = event.target as Node;
      if (rewritePopoverRef.current?.contains(target)) return;
      if (rewriteDoorRef.current?.contains(target)) return;
      resetRewrite();
    }
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [rewriteOpen, rewriteBusy, resetRewrite]);

  overlayOpenRef.current = overlayOpen || splitDraft !== null || rewriteOpen;

  /** Open the panel at the draft this source asks for. Returns false when
   *  the editor cannot take the command (locked, absent, or no page
   *  handler) — a menu token stays pending until a real open succeeds. */
  const openSplit = useCallback((source: SceneSplitSource): boolean => {
    const instance = editorRef.current;
    if (
      instance === null ||
      !instance.isEditable ||
      splitOpenRef.current ||
      onSplitRef.current === undefined
    ) {
      return false;
    }
    const draft = splitDraftFromEditor(instance, source);
    if (draft === null) return false;
    originalBodyRef.current = sceneTextFromDoc(instance.getJSON());
    splitOpenRef.current = true;
    splitPanel.current?.(true);
    setSplitError(null);
    setSplitBusy(false);
    setSplitDraft(draft);
    return true;
  }, []);

  /** Close the panel; a cancel (or a landed confirm) returns the caret to
   *  the prose. Cancel changes nothing — the typed `## ` stays literal. The
   *  panel's open state is also the prose's lock, and React lifts it a
   *  commit later; focusing while the editor is still non-editable can
   *  leave the caret on `<body>`. So when the prop allows editing, lift the
   *  lock on the live instance first, then focus — through applyEditability,
   *  so the accessible read-only state drops with contenteditable instead
   *  of trailing the focus by a render. */
  function closeSplit(returnFocus: boolean) {
    splitOpenRef.current = false;
    splitPanel.current?.(false);
    setSplitDraft(null);
    setSplitError(null);
    setSplitBusy(false);
    if (!returnFocus) return;
    const instance = editorRef.current;
    if (instance === null) return;
    if (editable) applyEditability(instance, true);
    instance.commands.focus();
  }

  /** One confirm, one answer: the page's request. A null result closes; a
   *  message key keeps the panel open with its localized error. The
   *  original body is read HERE, not at open: the accelerator's space lands
   *  after the panel exists, and a failed request must re-schedule every
   *  typed character. */
  async function confirmSplit(title: string) {
    const draft = splitDraft;
    const handler = onSplitRef.current;
    if (draft === null || handler === undefined || splitBusy) return;
    setSplitBusy(true);
    setSplitError(null);
    try {
      const instance = editorRef.current;
      const message = await handler({
        title: title.trim(),
        before: draft.before,
        after: splitAfter(draft, title),
        originalBody:
          instance === null ? originalBodyRef.current : sceneTextFromDoc(instance.getJSON()),
      });
      if (message === null) closeSplit(true);
      else setSplitError(message);
    } catch {
      setSplitError("writing.workspace.split.failed");
    } finally {
      setSplitBusy(false);
    }
  }

  const handleClipboard = useCallback(
    (payload: ClipboardPayload, at?: number): boolean => {
      const result = inspectClipboard(payload);
      if (!result.handled) {
        setPasteReport(null);
        return false;
      }
      setPasteReport(result.constructs.length > 0 ? result.constructs : null);
      // Whitespace alone canonicalizes to nothing; inserting the empty
      // paragraph would replace the selection with whitespace.
      if (result.insert !== null && result.insert.trim() !== "") {
        const instance = editorRef.current;
        if (instance === null) return false;
        const document = sceneDocFromText(result.insert);
        const content = document.content ?? [];
        if (at === undefined) instance.chain().focus().insertContent(content).run();
        else instance.chain().focus().insertContentAt(at, content).run();
      }
      return true;
    },
    [],
  );

  // The bar's measured height: the seat guard can only reject a boundary
  // seat once a real face has been measured. Null until then (jsdom's
  // zero-height mounts never write it).
  const barHeightRef = useRef<number | null>(null);
  // The sink bar's measured height — the twin ref for the twin seat guard.
  const sinkBarHeightRef = useRef<number | null>(null);
  const editor = useEditor({
    extensions: PROSE_EXTENSIONS,
    content: sceneDocFromText(body),
    immediatelyRender: false,
    onUpdate: ({ editor: instance }) => emit.current(sceneTextFromDoc(instance.getJSON())),
    editorProps: {
      attributes: {
        role: "textbox",
        "aria-multiline": "true",
        "aria-label": label,
      },
      handlePaste: (_view, event) => {
        const data = event.clipboardData;
        if (data === null) return false;
        return handleClipboard({
          text: data.getData("text/plain"),
          html: data.getData("text/html"),
          files: Array.from(data.files, (file) => file.type),
        });
      },
      // The `## ` accelerator is real TYPING only: paste and drop run
      // through handlePaste/handleDrop and never reach this prop, so they
      // can never open the command (spec §6.2). The space is left to be
      // inserted — cancel keeps the typed marker as literal text. The
      // implicit undefined return is ProseMirror's "not handled".
      handleTextInput: (view, from, to, text) => {
        if (!overlayOpenRef.current && isSplitAcceleratorInput(view.state, from, to, text)) {
          openSplit("accelerator");
        }
      },
      handleDrop: (view, event, _slice, moved) => {
        if (moved) return false;
        const data = event.dataTransfer;
        if (data === null) return false;
        // ProseMirror computes the drop point but leaves the selection alone;
        // insert at the point the writer actually dropped on.
        const at = view.posAtCoords({
          left: event.clientX,
          top: event.clientY,
        })?.pos;
        return handleClipboard(
          {
            text: data.getData("text/plain"),
            html: data.getData("text/html"),
            files: Array.from(data.files, (file) => file.type),
          },
          at,
        );
      },
    },
  });
  editorRef.current = editor;

  // The toolbar's pressed state is editor state, not render state: TipTap 3
  // does not re-render on every transaction, so `isActive` must be subscribed.
  const t = useTranslation();
  const shortcutKey = modShortcutKey();
  // The keycap's display glyph: the platform label the ghost pill already
  // spells (Ctrl / Cmd), beside the ARIA token the shortcuts announce.
  const modifierKey = splitShortcutLabel();
  const reportConstructs =
    pasteReport
      ?.map((construct) =>
        t(
          CONSTRUCT_LABELS[construct] ??
            "writing.workspace.editor.pasteConstruct.raw_html",
        ),
      )
      .join(", ") ?? "";
  const reportMessage =
    pasteReport === null
      ? ""
      : `${t("writing.workspace.editor.pasteReportTitle")} ${t(
          "writing.workspace.editor.pasteReportBody",
          { constructs: reportConstructs },
        )}`;

  const format = useEditorState({
    editor,
    selector: ({ editor: instance }) => ({
      bold: instance?.isActive("bold") ?? false,
      italic: instance?.isActive("italic") ?? false,
      bulletList: instance?.isActive("bulletList") ?? false,
      orderedList: instance?.isActive("orderedList") ?? false,
      tabAccepts: instance === null || instance === undefined ? false : ghostTabAccepts(instance.state),
      // The bar's eligibility: a standing non-empty selection while the
      // chrome may show — independent of the seat below, so a selection
      // that scrolled out of the region nulls the anchor without retiring
      // the seat listener that must restore the bar on scrolling back.
      selectionStands:
        showControl && instance != null && !instance.state.selection.empty && sinkProposal === null,
      // The floating control's seat: the selection's viewport rectangle,
      // re-read on every selection move (the result's shape drives the
      // re-render, exactly as the pressed state already does).
      anchor:
        showControl && instance != null && instance.view !== undefined && sinkProposal === null
          ? selectionAnchor(instance, barHeightRef.current)
          : null,
      sinkAnchor:
        sinkProposal !== null && instance != null && instance.view !== undefined
          ? sinkGhostAnchor(instance, sinkProposal, sinkBarHeightRef.current)
          : null,
    }),
  }) ?? {
    bold: false,
    italic: false,
    bulletList: false,
    orderedList: false,
    tabAccepts: false,
    selectionStands: false,
    anchor: null,
    sinkAnchor: null,
  };


  // The popover lives and dies with its captured selection (the blocker
  // fix): the moment the anchor falls (selection collapsed, scrolled out
  // of the region) or the live selection no longer is the captured range,
  // the popover resets — its state must never outlive the bar, or a stale
  // passage would resurface over a newer selection and hold the ghost's
  // keyboard capture down for the rest of the mount. A busy generate in
  // flight finishes first; the effect re-runs when it lands.
  useEffect(() => {
    if (!rewriteOpen || rewriteBusy) return;
    const range = rewriteRangeRef.current;
    const selection = editorRef.current?.state.selection;
    if (
      format.anchor === null ||
      selection === undefined ||
      range === null ||
      selection.from !== range.from ||
      selection.to !== range.to
    ) {
      resetRewrite();
    }
  }, [format.anchor, rewriteOpen, rewriteBusy, resetRewrite]);

  // The popover's height beside its seat (rewritePopoverTop): measured
  // before paint once it stands — the form face it opens on is the tallest
  // of its faces, so the measure stays conservative for the shorter
  // error/no-change faces (the flip may tip a few px early, never late
  // across the bar).
  useLayoutEffect(() => {
    if (!rewriteOpen) return;
    const node = rewritePopoverRef.current;
    if (node === null) return;
    setRewriteHeight(node.getBoundingClientRect().height);
  }, [rewriteOpen]);

  useEffect(() => {
    ready.current?.(editor ?? null);
    return () => ready.current?.(null);
  }, [editor]);

  // The zen focus mode (Task 18): a meta transaction carries the preset to
  // the plugin — the decorations recompute, the caret never moves. The
  // dispatch only fires on a real change (the plugin's own state is the
  // authority), so a re-render cannot spam the document with transactions.
  const focusMode = focus ?? "normal";
  useEffect(() => {
    if (editor === null) return;
    const current = ZEN_FOCUS.getState(editor.state)?.mode ?? "normal";
    if (current !== focusMode) {
      editor.view.dispatch(editor.state.tr.setMeta(ZEN_FOCUS, focusMode));
    }
  }, [editor, focusMode]);
  // The sink sync (stage 2, spec 8.3): the standing proposal rides a meta
  // transaction into the preview plugin — dispatched only on a real key
  // change, so a re-render cannot spam the document. A null proposal
  // clears; the plugin's own docChanged auto-clear already emptied the
  // decorations on the typing path, and the dedupe keeps this a no-op there.
  useEffect(() => {
    if (editor === null) return;
    const current = SINK_PROPOSAL.getState(editor.state)?.proposal ?? null;
    if (sinkProposalKey(current) === sinkProposalKey(sinkProposal)) return;
    editor.view.dispatch(editor.state.tr.setMeta(SINK_PROPOSAL, sinkProposal));
  }, [editor, sinkProposal]);
  // The comment anchors sync (2.4 Task 4): the checked anchors ride a
  // meta transaction into the decorations plugin -- dispatched only on
  // a real key change, so a re-render cannot spam the document (the
  // zen/sink syncs' own discipline). The plugin draws `current`/
  // `shifted` at checked offsets only.
  const anchorsInput = commentAnchors ?? [];
  useEffect(() => {
    if (editor === null) return;
    const current = COMMENT_ANCHORS.getState(editor.state)?.anchors ?? [];
    if (commentAnchorsKey(current) === commentAnchorsKey(anchorsInput)) return;
    editor.view.dispatch(editor.state.tr.setMeta(COMMENT_ANCHORS, anchorsInput));
  }, [editor, anchorsInput]);

  /** The comment action's capture: the standing selection as plain
   *  normal text with its surrounding context, through the anchor map
   *  -- never editor offsets as identity. The page's flush gate lands
   *  the words before the quote is sent (the panel's create). */
  const captureCommentSelection = useCallback(() => {
    const instance = editorRef.current;
    if (instance === null || onCommentSelection === undefined) return;
    const { from, to } = instance.state.selection;
    if (from === to) return;
    const index = buildAnchorIndex(instance.getJSON());
    const selection = editorSelectionToNormal(index, from, to);
    if (selection === null) return;
    onCommentSelection({
      quote: selection.quote,
      contextBefore: selection.contextBefore,
      contextAfter: selection.contextAfter,
    });
  }, [onCommentSelection]);

  // Creation focus (spec 8.6/R3): a null→standing transition seats the
  // caret at the captured anchor and focuses the prose WITHOUT a position
  // argument — focus() keeps the selection just set, focus("end") would
  // teleport to the tail. Desktop only: the guard stands focus down while
  // the mobile drawer covers the inert editor (spec 8.7/R9) — the ghost
  // still previews there.
  const prevSinkProposal = useRef<SinkProposal | null>(null);
  useEffect(() => {
    const was = prevSinkProposal.current;
    prevSinkProposal.current = sinkProposal;
    if (was !== null || sinkProposal === null || editor === null) return;
    if (sinkCreationFocusBlocked(editor)) return;
    // Direction preserved (anchor/head, never from/to): a backward
    // selection comes back backward, so the next Shift+Arrow adjusts
    // the end the writer originally moved.
    editor.view.dispatch(
      editor.state.tr.setSelection(
        TextSelection.create(editor.state.doc, sinkProposal.anchor, sinkProposal.head),
      ),
    );
    editor.commands.focus();
  }, [editor, sinkProposal]);

  // The swap window's lock (the Codacy fix): editability rides TipTap's own
  // setEditable — the view's contenteditable flips and ProseMirror gates the
  // edit events, the caret and the document untouched. No update emission:
  // a lock is not an edit, and a phantom onChange would schedule an autosave
  // of unchanged words. The effect runs on the live instance, so the lock
  // falls and lifts without a remount (a remount would re-initialize the
  // body — the very loss the window exists to prevent). An open split panel
  // is the second lock: its preview was cut at open, so editing behind it
  // would make the promised slices a lie. The accessible read-only state
  // rides the same lock: applyEditability writes contenteditable and
  // aria-readonly together — here and on the split close's early lift — so
  // the two cannot drift. ARIA's default for a textbox is not read-only:
  // only the lock writes the attribute, and the lift removes it rather than
  // writing "false".
  const canEdit = editable && splitDraft === null;
  useEffect(() => {
    if (editor === null) return;
    applyEditability(editor, canEdit);
  }, [editor, canEdit]);

  // The seat is viewport geometry: scrolling or resizing with a standing
  // selection moves it under a bar that drew no transaction of its own. The
  // bump re-renders, the selector re-runs, the anchor follows. The
  // subscription rides the bar's ELIGIBILITY — the standing selection, not
  // the anchor: a selection scrolled out of the region nulls the anchor,
  // and only the still-live listener can re-show the bar on scrolling back.
  // An idle editor (no standing selection) subscribes nothing.
  const [, bumpViewport] = useReducer((tick: number) => tick + 1, 0);
  const barEligible = format.selectionStands && canEdit;
  useEffect(() => {
    if (!barEligible) return;
    window.addEventListener("scroll", bumpViewport, { capture: true, passive: true });
    window.addEventListener("resize", bumpViewport);
    return () => {
      window.removeEventListener("scroll", bumpViewport, { capture: true });
      window.removeEventListener("resize", bumpViewport);
    };
  }, [barEligible]);

  // The sink bar's seat is viewport geometry too (spec 8.3): while a
  // proposal stands, scrolling or resizing re-seats the bar beneath the
  // ghost — the subscription rides the standing proposal, not the anchor.
  const sinkStanding = sinkProposal !== null;
  useEffect(() => {
    if (!sinkStanding) return;
    window.addEventListener("scroll", bumpViewport, { capture: true, passive: true });
    window.addEventListener("resize", bumpViewport);
    return () => {
      window.removeEventListener("scroll", bumpViewport, { capture: true });
      window.removeEventListener("resize", bumpViewport);
    };
  }, [sinkStanding]);

  // The bar's rendered bounds join the seat: the guard above can only use a
  // MEASURED height, so the mounted bar measures itself on every seat
  // re-render (layout effect — the correction lands before the paint). A
  // rendered top above the region's top hides the bar through the same bump
  // the scrolls ride; once hidden, nothing measures again — only the seat
  // logic (scroll or selection change) can re-set the anchor. No loop: the
  // unmounted bar measures nothing, and an in-region face bumps nothing.
  const barRef = useRef<HTMLDivElement | null>(null);
  useLayoutEffect(() => {
    const node = barRef.current;
    if (node === null || editor === null) return;
    const rect = node.getBoundingClientRect();
    if (rect.height <= 0) return;
    barHeightRef.current = rect.height;
    const bounds = proseScrollRegion(editor.view.dom).getBoundingClientRect();
    if (rect.top < bounds.top) bumpViewport();
  });
  const sinkBarRef = useRef<HTMLDivElement | null>(null);
  useLayoutEffect(() => {
    const node = sinkBarRef.current;
    if (node === null || editor === null) return;
    const rect = node.getBoundingClientRect();
    if (rect.height <= 0) return;
    sinkBarHeightRef.current = rect.height;
    const bounds = proseScrollRegion(editor.view.dom).getBoundingClientRect();
    if (rect.bottom > bounds.bottom) bumpViewport();
  });

  // The manuscript's language rides the ProseMirror element itself, so the
  // prose's own faces resolve there (globals.css's :lang() rules) and a
  // screen reader speaks the words in their language. Nothing named, the
  // attribute comes off and the prose keeps the interface's language.
  useEffect(() => {
    if (editor === null) return;
    if (language != null) editor.view.dom.setAttribute("lang", language);
    else editor.view.dom.removeAttribute("lang");
  }, [editor, language]);

  // The zen entry's seat: the caret lands at the prose tail once the
  // instance exists — the writer continues where the scene stands. The
  // page's split handoff rides the same seat: the created scene's editor
  // asks for the focus through the module flag (the desk's zen-return
  // pattern), consumed exactly once by the instance that mounts.
  useEffect(() => {
    if (editor === null) return;
    const owed = takeEditorFocus();
    if (autoFocus || owed) editor.commands.focus("end");
  }, [editor, autoFocus]);

  // A menu-originated split: one request token opens one panel. The token
  // is consumed only when the editor can actually take the command; a zen
  // transition's lock leaves it pending, and the next editable render opens
  // it. A later remount (a selection) cannot replay a consumed token.
  const splitAvailable = onSplit !== undefined;
  useEffect(() => {
    if (editor === null || splitRequest === undefined || !splitAvailable) return;
    if (splitRequest.token <= 0 || splitRequest.token === consumedSplitToken.current) return;
    if (!canEdit) return;
    if (openSplit("menu")) consumedSplitToken.current = splitRequest.token;
  }, [editor, splitRequest, openSplit, canEdit, splitAvailable]);

  /** Tab's acceptance: the proposal's normalized text joins the tail, an
   *  empty scene takes it alone. The insertion emits through onUpdate →
   *  onChange: the autosave chain owns the write, the one path every edit
   *  rides. The ghost dismisses FIRST, so the emission finds no standing
   *  proposal to drop again. */
  const accept = useCallback(() => {
    const proposal = ghost.current;
    // A locked prose (the swap window) refuses the acceptance too: the
    // inserted words would die with the unmount. The proposal stands for
    // the next face — the page's one continuation rides the swap.
    if (
      editor === null ||
      !editor.isEditable ||
      proposal == null ||
      proposal.phase !== "pending" ||
      proposal.text === ""
    ) {
      return;
    }
    const normalized = sceneDocFromText(proposal.text);
    proposal.dismiss();
    const size = editor.state.doc.content.size;
    const content = normalized.content ?? [];
    if (sceneTextFromDoc(editor.getJSON()).trim() === "") {
      editor.commands.insertContentAt({ from: 0, to: size }, content);
    } else {
      editor.commands.insertContentAt(size, content);
    }
    editor.commands.focus("end");
  }, [editor]);
  const acceptRef = useRef(accept);
  acceptRef.current = accept;
  /** Exact rejection (spec 8.4/8.6, finding 7): dismiss first, then seat
   *  the selection back on the captured anchor and refocus WITHOUT a
   *  position argument — focus() keeps the selection just set. Shared by
   *  Esc and the bar's Verwerfen button; the button path is the one that
   *  needs the refocus (the click moved DOM focus to chrome). */
  const rejectSink = useCallback(() => {
    const standing = sinkRef.current?.proposal ?? null;
    if (standing === null) return;
    sinkOutcome.current = "rejected";
    sinkRef.current?.dismiss();
    const instance = editorRef.current;
    if (instance === null) return;
    instance.view.dispatch(
      instance.state.tr.setSelection(
        TextSelection.create(instance.state.doc, standing.anchor, standing.head),
      ),
    );
    instance.commands.focus();
  }, []);
  const rejectSinkRef = useRef(rejectSink);
  rejectSinkRef.current = rejectSink;

  /** Acceptance (spec 8.4): the transaction is BUILT first — a build
   *  failure leaves the proposal standing, nothing dispatched — then
   *  the proposal dismisses, so the emission's typing-dismissal finds
   *  nothing to drop and never eats the acceptance, and only then does
   *  the one open-slice transaction dispatch; the editor refocuses
   *  WITHOUT a position argument (focus("end") would teleport from a
   *  mid-document anchor). Refused while locked: the proposal stands
   *  for the next face (the bar's disabled face and this live check are
   *  the same lock read twice). */
  const acceptSink = useCallback(() => {
    const instance = editorRef.current;
    const standing = sinkRef.current?.proposal ?? null;
    if (instance === null || standing === null || !instance.isEditable) return;
    let transaction: Transaction;
    try {
      transaction = buildSinkAccept(instance, standing);
    } catch {
      // Unbuildable anchor: the proposal stands, nothing dispatches.
      return;
    }
    sinkOutcome.current = "accepted";
    sinkRef.current?.dismiss();
    instance.view.dispatch(transaction);
    instance.commands.focus();
  }, []);
  const acceptSinkRef = useRef(acceptSink);
  acceptSinkRef.current = acceptSink;

  // The ghost's keyboard contract, in the CAPTURE phase: while the prose
  // has the floor, Esc dismisses and the leave guard's bubble-phase handler
  // never sees that press. A foreground modal, drawer or guard stands the
  // contract down entirely (#1012): its own Esc and focus trap answer
  // first, and the ghost keeps the proposal for the next press. Tab
  // accepts only at the prose's seat (`ghostTabAccepts`) — inside a list
  // item Tab is the list's indent key; everywhere else it keeps its native
  // meaning. The listener subscribes once and reads the overlay flag from
  // its ref: a shell menu opening in the same commit must be honored by this
  // listener before any passive re-subscription (#1135).
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (overlayOpenRef.current) return;
      // The sink proposal owns Esc first while it stands (spec 8.6): only
      // inside the prose, where Tab/Esc mean accept/reject — outside, the
      // press is the chrome's own and the proposal waits. Tab/Mod+Enter
      // accept beside it below.
      const standingSink = sinkRef.current?.proposal ?? null;
      if (standingSink !== null && event.key === "Escape") {
        const target = event.target;
        if (target instanceof HTMLElement && target.closest(".workspace-prose-live") !== null) {
          event.preventDefault();
          event.stopPropagation();
          rejectSinkRef.current();
        }
        return;
      }
      // Tab and Mod+Enter accept while a sink stands (spec 8.6, ruling
      // R4: Tab anywhere in the prose — the drawn bar names it
      // unconditionally). Beside the ghost branch below, whose seat rule
      // is untouched when no sink stands; while one stands, the sink owns
      // both keys and the ghost waits (spec 8.8).
      if (
        standingSink !== null &&
        ((event.key === "Tab" && !event.shiftKey) ||
          (event.key === "Enter" && (event.ctrlKey || event.metaKey) && !event.shiftKey))
      ) {
        const target = event.target;
        if (target instanceof HTMLElement && target.closest(".workspace-prose-live") !== null) {
          event.preventDefault();
          event.stopPropagation();
          acceptSinkRef.current();
        }
        return;
      }
      const proposal = ghost.current;
      if (proposal == null || proposal.phase === "idle") return;
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        proposal.dismiss();
        return;
      }
      if (event.key === "Tab" && !event.shiftKey && proposal.phase === "pending") {
        const target = event.target;
        if (target instanceof HTMLElement && target.closest(".workspace-prose-live") !== null) {
          const instance = editorRef.current;
          if (instance === null || !ghostTabAccepts(instance.state)) return;
          event.preventDefault();
          event.stopPropagation();
          acceptRef.current();
        }
        return;
      }
      if (
        event.key === "Enter" &&
        (event.ctrlKey || event.metaKey) &&
        !event.shiftKey &&
        proposal.phase === "pending"
      ) {
        const target = event.target;
        if (target instanceof HTMLElement && target.closest(".workspace-prose-live") !== null) {
          event.preventDefault();
          event.stopPropagation();
          acceptRef.current();
        }
      }
    }
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, []);

  // The split command's keyboard door: Mod-Shift-Enter in the prose opens
  // the same confirmation the `## ` accelerator and the scene menu do. A
  // foreground overlay owns the keyboard first; the panel itself is covered
  // by the overlay ref (an open command never opens a second one).
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.repeat) return;
      if (!(event.key === "Enter" && event.shiftKey && (event.ctrlKey || event.metaKey))) return;
      if (overlayOpenRef.current) return;
      const target = event.target;
      if (!(target instanceof HTMLElement) || target.closest(".workspace-prose-live") === null) return;
      event.preventDefault();
      event.stopPropagation();
      openSplit("shortcut");
    }
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [openSplit]);

  // The streaming start moves the caret to the prose tail — the ghost
  // appears where the writer now sits, and Tab's seat is ready. The focus
  // lands once per streaming spell, whichever arrives last: the phase or
  // the editor instance (the mount order is not the page's to choose).
  const streamFocused = useRef(false);
  useEffect(() => {
    const phase = continuation?.phase ?? "idle";
    if (phase !== "streaming") {
      streamFocused.current = false;
      return;
    }
    if (!streamFocused.current && editor !== null) {
      streamFocused.current = true;
      editor.commands.focus("end");
    }
  }, [continuation?.phase, editor]);

  // The ghost's voice: the hidden live region stands empty from mount, and
  // its text flips AT each transition — a live region speaks changes, never
  // initial content, so a region mounted populated would stay silent. A
  // stream start from rest (idle, or a retry after an error) speaks the
  // writing voice (#900); the streaming→pending handoff speaks the arrival.
  // Leaving the ghost clears the words: the next proposal's identical text
  // is a change again, not a silence. No other phase transition speaks.
  const [arrival, setArrival] = useState("");
  const prevPhase = useRef(phase);
  useEffect(() => {
    const wasStreaming = prevPhase.current === "streaming";
    if (!wasStreaming && phase === "streaming") {
      setArrival(t("writing.workspace.ghost.writing"));
    } else if (wasStreaming && phase === "pending") {
      setArrival(t("writing.workspace.ghost.ready"));
    } else if (phase !== "streaming" && phase !== "pending") {
      setArrival("");
    }
    prevPhase.current = phase;
  }, [phase, t]);

  // The sink's voice (spec 8.6): standing speaks readiness, an outcome
  // dismissal speaks its ending, any other dismissal clears the words —
  // the region itself stands mounted empty (below), so every flip is a
  // change a live region can speak.
  useEffect(() => {
    const was = sinkAnnouncePrev.current;
    sinkAnnouncePrev.current = sinkProposal;
    if (was === null && sinkProposal !== null) {
      sinkOutcome.current = null;
      setSinkAnnouncement(t("writing.chat.sinkReady"));
    } else if (was !== null && sinkProposal === null) {
      if (sinkOutcome.current === "accepted") {
        setSinkAnnouncement(t("writing.chat.sinkAccepted"));
      } else if (sinkOutcome.current === "rejected") {
        setSinkAnnouncement(t("writing.chat.sinkRejected"));
      } else {
        setSinkAnnouncement("");
      }
      sinkOutcome.current = null;
    }
  }, [sinkProposal, t]);

  return (
    <>
      {/* The locked face (D6, verbatim where the states sheet draws it): the
          read-only note stands where the formatting chrome would. The note is
          a SCENE lock's face — the confirmed split's lock, the one the leg
          exercises — not every editable=false: the zen swap's transient lock
          (the workspace's zenBusy window) draws neither bar nor note. It
          hides with the chrome in zen (showControl). */}
      {editor !== null && showControl && splitDraft !== null && (
        <p
          data-testid="editor-read-only-note"
          className="mb-2 font-sans text-meta text-muted"
        >
          {t("writing.workspace.editor.readOnly")}
        </p>
      )}
      {/* The static block row (O3 — the lists wave's landed affordance):
          the list and divider commands keep their row, under its own
          catalog name so the floating bar never shares it (row 11). The row
          renders only under the lifted lock, so the buttons carry no
          disabled state; the `editor.isEditable` guard on each click covers
          the one-frame window where the lock just lifted and the render ran
          before the live instance's own setEditable effect did. */}
      {editor !== null && showControl && canEdit && (
        <div
          role="group"
          aria-label={t("writing.workspace.editor.blockFormatting")}
          className="mb-2 flex items-center gap-1 font-sans"
        >
          <button
            type="button"
            aria-label={`${t("writing.workspace.editor.bulletList")}: •`}
            aria-keyshortcuts={`${shortcutKey}+Shift+8`}
            aria-pressed={format.bulletList}
            onClick={() => {
              if (editor.isEditable) editor.chain().focus().toggleBulletList().run();
            }}
            className={`flex h-7 w-7 items-center justify-center rounded-[var(--radius-sm)] text-sm text-muted transition-colors hover:bg-surface-container hover:text-foreground ${FOCUS}`}
          >
            <span aria-hidden="true">•</span>
          </button>
          <button
            type="button"
            aria-label={`${t("writing.workspace.editor.orderedList")}: 1.`}
            aria-keyshortcuts={`${shortcutKey}+Shift+7`}
            aria-pressed={format.orderedList}
            onClick={() => {
              if (editor.isEditable) editor.chain().focus().toggleOrderedList().run();
            }}
            className={`flex h-7 w-7 items-center justify-center rounded-[var(--radius-sm)] text-sm text-muted transition-colors hover:bg-surface-container hover:text-foreground ${FOCUS}`}
          >
            <span aria-hidden="true">1.</span>
          </button>
          <button
            type="button"
            aria-label={`${t("writing.workspace.editor.divider")}: —`}
            onClick={() => {
              if (editor.isEditable) editor.chain().focus().setHorizontalRule().run();
            }}
            className={`flex h-7 w-7 items-center justify-center rounded-[var(--radius-sm)] text-sm text-muted transition-colors hover:bg-surface-container hover:text-foreground ${FOCUS}`}
          >
            <span aria-hidden="true">—</span>
          </button>
        </div>
      )}
      {/* A live region speaks changes only; it mounts empty and the report
          text changes at each paste. The visible box carries no role. */}
      <p
        aria-live="polite"
        aria-atomic="true"
        data-testid="paste-announcement"
        className="sr-only"
      >
        {reportMessage}
      </p>
      {pasteReport !== null && pasteReport.length > 0 && (
        <div
          data-testid="paste-report"
          className="mb-2 flex items-start justify-between gap-2 rounded-[var(--radius-sm)] border border-border bg-panel px-3 py-2 font-sans text-meta text-foreground"
        >
          <p>
            <span className="font-semibold">
              {t("writing.workspace.editor.pasteReportTitle")}
            </span>{" "}
            {t("writing.workspace.editor.pasteReportBody", {
              constructs: reportConstructs,
            })}
          </p>
          <button
            type="button"
            aria-label={t("writing.workspace.editor.pasteReportDismiss")}
            onClick={() => setPasteReport(null)}
            className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:bg-surface-container hover:text-foreground ${FOCUS}`}
          >
            <Icon name="cross" size={12} />
          </button>
        </div>
      )}
      <EditorContent
        editor={editor}
        // The editorial face the read-only port drew, inherited: the serif,
        // the draft's 1.85 leading and manuscript scale. The paragraph
        // justify, gap and drop cap ride globals.css (.workspace-prose-live).
        // The focus ring is the shell's own — visible whenever the caret is
        // inside, gone when it leaves (the MarkdownEditor's F18 pattern).
        className={`workspace-prose-live ${SERIF} rounded-[var(--radius-sm)] text-[1.18rem] leading-[1.85] text-foreground/95 focus-within:ring-2 focus-within:ring-focus md:text-[1.22rem]`}
      />
      {/* The floating control (D1 — placement A): the RAC toolbar floats
          above the selection while the prose is editable and the selection
          is non-empty; it hides at an empty caret, under a lock and in zen
          (showControl). The wrapper carries the seat — fixed to the
          selection's viewport rectangle, centered above it — the toolbar
          inside keeps the semantics and the arrow-key walk (the RAC
          Toolbar's own). The toggles keep the editor's floor: mousedown is
          taken so the pointer click cannot drop the selection it edits. */}
      {editor !== null && showControl && canEdit && format.anchor !== null && (
        <div
          ref={barRef}
          data-testid="floating-format-bar"
          className="pointer-events-none fixed z-30"
          style={{
            left: format.anchor.midX,
            top: format.anchor.top - BAR_GAP,
            transform: "translate(-50%, -100%)",
          }}
        >
          <Toolbar
            aria-label={t("writing.workspace.editor.formatting")}
            className="editor-float-bar pointer-events-auto flex items-center gap-1 font-sans not-italic"
          >
            <span aria-hidden="true" className="editor-float-caret" />
            {/* No aria-label on the toggles: the visible label span IS the
                name (WCAG 2.5.3 — say what you see), and an explicit label
                re-runs into axe's label-content-name-mismatch, whose
                pixel-weighted visible text includes the drafted keycap's
                words. The glyph and the keycap stay aria-hidden decor: the
                shortcut's AT name is aria-keyshortcuts' own. */}
            <span className="relative inline-flex">
              <button
                type="button"
                aria-keyshortcuts={`${shortcutKey}+B`}
                aria-pressed={format.bold}
                aria-describedby="editor-format-bold-tip"
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => {
                  if (editor.isEditable) editor.chain().focus().toggleBold().run();
                }}
                className="editor-float-toggle"
              >
                <span aria-hidden="true" className="editor-float-glyph font-bold">
                  B
                </span>
                <span>{t("writing.workspace.editor.bold")}</span>
                <kbd aria-hidden="true" className="editor-float-keycap">
                  {`${modifierKey} + B`}
                </kbd>
              </button>
              <span id="editor-format-bold-tip" role="tooltip" className="editor-float-tip">
                {`${t("writing.workspace.editor.bold")} (${modifierKey} + B)`}
              </span>
            </span>
            <span className="relative inline-flex">
              <button
                type="button"
                aria-keyshortcuts={`${shortcutKey}+I`}
                aria-pressed={format.italic}
                aria-describedby="editor-format-italic-tip"
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => {
                  if (editor.isEditable) editor.chain().focus().toggleItalic().run();
                }}
                className="editor-float-toggle"
              >
                <span aria-hidden="true" className="editor-float-glyph italic">
                  I
                </span>
                <span>{t("writing.workspace.editor.italic")}</span>
                <kbd aria-hidden="true" className="editor-float-keycap">
                  {`${modifierKey} + I`}
                </kbd>
              </button>
              <span id="editor-format-italic-tip" role="tooltip" className="editor-float-tip">
                {`${t("writing.workspace.editor.italic")} (${modifierKey} + I)`}
              </span>
            </span>
            {onRewrite !== undefined && (
              <span className="relative inline-flex">
                <button
                  type="button"
                  ref={rewriteDoorRef}
                  data-testid="rewrite-door"
                  aria-haspopup="dialog"
                  aria-expanded={rewriteOpen}
                  aria-controls="rewrite-popover"
                  onMouseDown={(event) => event.preventDefault()}
                  onClick={() => {
                    if (rewriteOpen) {
                      if (!rewriteBusy) closeRewrite(true);
                    } else openRewrite();
                  }}
                  className="editor-float-toggle"
                >
                  <span aria-hidden="true" className="editor-float-glyph">
                    <Icon name="editNote" size={13} />
                  </span>
                  <span>{t("writing.workspace.proposals.rewrite")}</span>
                </button>
              </span>
            )}
            {onCommentSelection !== undefined && (
              <span className="relative inline-flex">
                <button
                  type="button"
                  data-testid="comment-on-passage"
                  onMouseDown={(event) => event.preventDefault()}
                  onClick={captureCommentSelection}
                  className="editor-float-toggle"
                >
                  <span>{t("writing.comments.commentOnPassage")}</span>
                </button>
              </span>
            )}
          </Toolbar>
        </div>
      )}
      {/* The rewrite popover (contract 2.2, Task 3) — the drafted dialog
          under the selection's last line (the archive's top-full seat):
          tone segment, instruction field, Cancel/Generate. A sibling of
          the measured bar wrapper (never inside it — the seat guard reads
          the wrapper's height), clamped inside the viewport on narrow
          screens and tipped above the bar near the bottom edge. Its
          passage was captured at open, and the popover dies with that
          selection (the reset effect above) — never over a newer one. */}
      {onRewrite !== undefined && rewriteOpen && editor !== null && format.anchor !== null && (
        <div
          ref={rewritePopoverRef}
          id="rewrite-popover"
          data-testid="rewrite-popover"
          role="dialog"
          aria-label={t("writing.workspace.proposals.rewriteSelection")}
          onKeyDown={(event) => {
            if (event.key === "Escape" && !rewriteBusy) {
              event.preventDefault();
              closeRewrite(true);
            }
          }}
          className="fixed z-40 max-h-[calc(100dvh_-_16px)] w-[280px] max-w-[calc(100vw-1rem)] overflow-y-auto rounded-[var(--radius-control)] border border-border bg-panel p-3 text-left shadow-overlay"
          style={{
            left: `clamp(148px, ${format.anchor.midX}px, calc(100vw - 148px))`,
            top: rewritePopoverTop({
              anchorTop: format.anchor.top,
              anchorBottom: format.anchor.bottom,
              barHeight: barHeightRef.current ?? 0,
              popoverHeight: rewriteHeight,
              viewportHeight: window.innerHeight,
            }),
            transform: "translate(-50%, 0)",
          }}
        >
          <h4 className="mb-2.5 text-meta font-semibold text-foreground">
            {t("writing.workspace.proposals.rewriteSelection")}
          </h4>
          {rewriteRefusalKey !== null ? (
            <div className="space-y-2.5">
              <p role="alert" className="text-meta leading-relaxed text-danger">
                {t(rewriteRefusalKey)}
              </p>
              <div className="flex items-center justify-end pt-1">
                <button
                  type="button"
                  onClick={() => closeRewrite(true)}
                  className={`rounded-[var(--radius-control)] border border-border px-2.5 py-1 text-meta font-medium text-muted transition-colors hover:text-foreground ${FOCUS}`}
                >
                  {t("writing.workspace.proposals.close")}
                </button>
              </div>
            </div>
          ) : rewriteNoChange ? (
            <div className="space-y-2.5">
              <p role="status" className="text-meta leading-relaxed text-muted">
                {t("writing.workspace.proposals.noChange")}
              </p>
              <div className="flex items-center justify-end pt-1">
                <button
                  type="button"
                  onClick={() => closeRewrite(true)}
                  className={`rounded-[var(--radius-control)] border border-border px-2.5 py-1 text-meta font-medium text-muted transition-colors hover:text-foreground ${FOCUS}`}
                >
                  {t("writing.workspace.proposals.close")}
                </button>
              </div>
            </div>
          ) : (
            <div className="space-y-2.5">
              <div>
                <span className="mb-1 block text-eyebrow font-medium text-muted">
                  {t("writing.workspace.proposals.toneLabel")}
                </span>
                <div
                  role="group"
                  aria-label={t("writing.workspace.proposals.toneLabel")}
                  className="grid grid-cols-3 gap-1 rounded-[var(--radius-control)] border border-border bg-surface-container-low p-0.5"
                >
                  {(
                    [
                      ["neutral", "writing.workspace.proposals.toneNeutral"],
                      ["laconic", "writing.workspace.proposals.toneLaconic"],
                      ["poetic", "writing.workspace.proposals.tonePoetic"],
                    ] as const
                  ).map(([value, key]) => (
                    <button
                      key={value}
                      type="button"
                      data-testid={`rewrite-tone-${value}`}
                      aria-pressed={rewriteTone === value}
                      disabled={rewriteBusy}
                      onClick={() => setRewriteTone(value)}
                      className={`rounded-[var(--radius-sm)] px-2 py-1 text-eyebrow font-medium transition-colors ${
                        rewriteTone === value
                          ? "bg-surface text-foreground shadow-card"
                          : "text-muted hover:text-foreground"
                      } ${FOCUS}`}
                    >
                      {t(key)}
                    </button>
                  ))}
                </div>
              </div>
              <div>
                <label
                  htmlFor="rewrite-instruction"
                  className="mb-1 block text-eyebrow font-medium text-muted"
                >
                  {t("writing.workspace.proposals.instructionLabel")}
                </label>
                <textarea
                  ref={rewriteFieldRef}
                  id="rewrite-instruction"
                  data-testid="rewrite-instruction"
                  rows={2}
                  maxLength={REWRITE_INSTRUCTION_MAX_LENGTH}
                  disabled={rewriteBusy}
                  value={rewriteInstruction}
                  placeholder={t("writing.workspace.proposals.instructionPlaceholder")}
                  onChange={(event) => setRewriteInstruction(event.target.value)}
                  className="w-full rounded-[var(--radius-control)] border border-border bg-surface-container-low px-2.5 py-1.5 text-meta text-foreground placeholder:text-muted focus:outline-none focus-visible:ring-2 focus-visible:ring-focus"
                />
              </div>
              {rewriteError !== null && (
                <p
                  role="alert"
                  data-testid="rewrite-error"
                  className="text-meta leading-relaxed text-danger"
                >
                  {t(rewriteError)}
                </p>
              )}
              <div className="flex items-center justify-end gap-1.5 pt-1">
                <button
                  type="button"
                  disabled={rewriteBusy}
                  onClick={() => closeRewrite(true)}
                  className={`rounded-[var(--radius-control)] border border-border px-2.5 py-1 text-meta font-medium text-muted transition-colors hover:text-foreground disabled:cursor-not-allowed disabled:opacity-60 ${FOCUS}`}
                >
                  {t("writing.workspace.proposals.cancel")}
                </button>
                <button
                  type="button"
                  data-testid="rewrite-generate"
                  disabled={rewriteBusy}
                  aria-busy={rewriteBusy}
                  onClick={() => void submitRewrite()}
                  className={`rounded-[var(--radius-control)] bg-primary px-3 py-1 text-meta font-semibold text-primary-foreground shadow-card transition-[opacity] hover:opacity-95 disabled:cursor-not-allowed disabled:opacity-60 ${FOCUS}`}
                >
                  {rewriteBusy
                    ? t("writing.workspace.proposals.generating")
                    : t("writing.workspace.proposals.generate")}
                </button>
              </div>
            </div>
          )}
        </div>
      )}
      {/* The sink proposal bar (stage 2, spec 8.3): a React sibling of the
          textbox — never inside the widget — seated directly beneath the
          ghost span's end (the seat above). Two real buttons with their
          keycaps; accept disabled while the prose is locked (its handler
          re-reads the same lock live before dispatching). */}
      {editor !== null && sinkProposal !== null && format.sinkAnchor !== null && (
        <div
          ref={sinkBarRef}
          data-testid="sink-bar"
          // Above the floating prompt pill (z-30): a ghost seated low puts
          // this bar over the pill's corner, and the proposal's own doors
          // must stay clickable while it stands.
          className="pointer-events-none fixed z-40"
          style={{
            left: format.sinkAnchor.midX,
            top: format.sinkAnchor.bottom + BAR_GAP,
            transform: "translate(-50%, 0)",
          }}
        >
          <div className="pointer-events-auto flex items-center gap-2 font-sans">
            <button
              type="button"
              data-testid="sink-accept"
              onClick={acceptSink}
              disabled={!canEdit}
              aria-keyshortcuts={`Tab ${modShortcutKey()}+Enter`}
              className={`inline-flex items-center gap-1.5 rounded-full bg-primary px-3 py-1 text-eyebrow font-medium text-primary-foreground shadow-card transition-[opacity] hover:opacity-95 disabled:cursor-not-allowed disabled:opacity-60 ${FOCUS}`}
            >
              <kbd className="rounded-[var(--radius-sm)] border border-primary-foreground/40 px-1 font-mono text-eyebrow">
                Tab
              </kbd>
              <span>{t("writing.chat.acceptProposal")}</span>
            </button>
            <button
              type="button"
              data-testid="sink-reject"
              onClick={rejectSink}
              aria-keyshortcuts="Escape"
              className={`inline-flex items-center gap-1.5 rounded-full border border-border bg-panel px-3 py-1 text-eyebrow font-medium text-foreground shadow-card transition-[opacity] hover:opacity-95 ${FOCUS}`}
            >
              <kbd className="rounded-[var(--radius-sm)] border border-border px-1 font-mono text-eyebrow">
                Esc
              </kbd>
              <span>{t("writing.workspace.ghost.discard")}</span>
            </button>
          </div>
        </div>
      )}      {/* The confirmed split — non-modal, under the prose it would cut.
          Nothing is written until its confirm; Cancel leaves the typed
          marker exactly where it stands. */}
      {splitDraft !== null && (
        <SceneSplitPanel
          draft={splitDraft}
          busy={splitBusy}
          error={splitError}
          onConfirm={(title) => void confirmSplit(title)}
          onCancel={() => closeSplit(true)}
        />
      )}
      {/* The ghost's voice — visually hidden, mounted empty, filled at each
          phase transition (the effect above: the stream's start and the
          arrival). It stands whenever the ghost layer does, so the words
          are always a CHANGE. */}
      {/* The sink's voice — the ghost region's twin: present wherever a
          sink controller stands (the desk; zen mounts none), mounted
          empty from that first render and filled at each
          standing/accepted/rejected transition by the effect above. The
          preview widget and the bar are NOT live regions (spec 8.6). */}
      {sink != null && (
        <p role="status" data-testid="sink-announcement" className="sr-only">
          {sinkAnnouncement}
        </p>
      )}
      {continuation != null && (
        <p role="status" data-testid="ghost-announcement" className="sr-only">
          {arrival}
        </p>
      )}
      {/* The ghost stands at the tail, outside the document — the scene's
          own words are the textbox's alone until Tab accepts. */}
      {phase === "streaming" && <GhostStreaming text={continuation?.text ?? ""} />}
      {phase === "pending" && (
        <GhostPending
          text={continuation?.text ?? ""}
          onAccept={accept}
          tabAccepts={format.tabAccepts}
          locked={!canEdit}
        />
      )}
      {phase === "error" && (
        <GhostError
          errorCode={continuation?.errorCode ?? null}
          onRetry={() => continuation?.retry()}
          onDismiss={() => continuation?.dismiss()}
        />
      )}
    </>
  );
}
