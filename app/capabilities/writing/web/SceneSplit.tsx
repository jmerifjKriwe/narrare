/**
 * The confirmed scene split (the 2026-12-02 scene-prose/2 change) — the
 * editor's half of „Szene teilen": the draft the caret asks for, the `## `
 * accelerator's pure detector, and the non-modal confirmation panel.
 *
 * The command creates NOTHING until confirmed (spec §6.2): typing `## ` at
 * the start of a top-level empty paragraph, the scene menu, or
 * Mod-Shift-Enter only computes a draft and opens the panel. Cancel leaves
 * the typed text exactly where it was — the marker paragraph stays literal
 * prose, and the serializer escapes it on the way out.
 *
 * The split point is the caret's top-level block:
 * - a paragraph becomes the new scene's title and is removed from the body
 *   only when the confirmed title is the paragraph's own; an empty title, or
 *   one the writer typed over it, keeps the paragraph at the start of the
 *   new scene's body, so no text is lost;
 * - the `## ` marker paragraph is always removed — it was the command
 *   itself, not prose;
 * - any other block (a list, a thematic break) splits BEFORE the block, and
 *   the title comes from the panel alone.
 *
 * The slices are canonical `scene-prose/2` text, produced by the same
 * serializer the autosave and the backend use. The page owns the one
 * request and the undo offer; this module only shapes the ask.
 */
import type { Editor, JSONContent } from "@tiptap/core";
import type { EditorState } from "@tiptap/pm/state";
import { useEffect, useId, useRef, useState } from "react";

import { type MessageKey, useTranslation } from "@shell/lib/i18n";

import { sceneTextFromDoc } from "./sceneDoc";
import { FOCUS } from "@shell/ui/card";

/** The payload the editor hands the page: the two canonical slices, the
 *  new scene's title, and the body the editor held when confirm was pressed
 *  (the failure path re-schedules it). The compare-and-swap stamp is NOT
 *  here: the page owns the autosave and reads its live document stamp, one
 *  authority for the guard. */
export interface SceneSplitRequest {
  title: string;
  before: string;
  after: string;
  originalBody: string;
}

/** The draft the caret yields: the door it came from, the title the panel
 *  starts with, the serialized paragraph a cleared title restores, the two
 *  canonical slices, and whether the paragraph was the `## ` command. */
export interface SceneSplitDraft {
  source: SceneSplitSource;
  defaultTitle: string;
  /** The block that became the title, serialized as canonical text (marks
   *  and hard breaks kept). When the title is cleared or replaced it is
   *  restored verbatim, not rebuilt from `defaultTitle`'s plain text —
   *  otherwise a bold run would flatten and a leading `-`/`---` would turn
   *  into a list or divider. Empty when no block left the body (marker,
   *  list, over-long paragraph, menu). */
  restoreBody: string;
  before: string;
  after: string;
  marker: boolean;
}

/** The source the draft was asked for — the marker is only the accelerator's
 *  (a literal `##` typed by hand through the menu is prose). */
export type SceneSplitSource = "accelerator" | "shortcut" | "menu";

/** The new scene's title bound, the backend schema's own (SceneCreate 200). */
const TITLE_MAX_LENGTH = 200;

/** Clamp a title to the schema's bound by code points, so an emoji counts
 *  once and a long paragraph can never reach a 422. */
function clampTitle(value: string): string {
  return [...value].slice(0, TITLE_MAX_LENGTH).join("");
}

/** The modifier the panel's shortcut hint names — Cmd on Apple platforms,
 *  Ctrl elsewhere. The shortcut itself is ProseMirror/Mod, so the hint must
 *  not hardcode one platform's key. */
export function isApplePlatform(): boolean {
  if (typeof navigator === "undefined") return false;
  return /Mac|iPhone|iPad|iPod/.test(navigator.userAgent);
}

/** The ARIA modifier token for `aria-keyshortcuts` — `Meta` is the standard
 *  name for Apple's Command key, `Control` for everywhere else. */
export function modShortcutKey(): "Meta" | "Control" {
  return isApplePlatform() ? "Meta" : "Control";
}

/** The human label for the panel's hint: Cmd on Apple, Ctrl elsewhere. */
export function splitShortcutLabel(): string {
  return isApplePlatform() ? "Cmd" : "Ctrl";
}

function serializeBlocks(nodes: JSONContent[]): string {
  return sceneTextFromDoc({ type: "doc", content: nodes });
}

/**
 * The draft at the editor's caret. `null` when the document has no
 * top-level block under the selection (an empty document is one empty
 * paragraph, so the editor never produces it in practice).
 */
export function splitDraftFromEditor(
  editor: Editor,
  source: SceneSplitSource,
): SceneSplitDraft | null {
  // The scene MENU has no caret of its own: a row-level command must not
  // guess where the writer would have clicked. It is the safe end-of-scene
  // split — the whole body stays, the new scene starts empty and takes the
  // title from the panel. Only the shortcut keeps the caret's line.
  if (source === "menu") {
    return {
      source,
      defaultTitle: "",
      restoreBody: "",
      before: sceneTextFromDoc(editor.getJSON()),
      after: "",
      marker: false,
    };
  }
  const { selection } = editor.state;
  const $from = selection.$from;
  if ($from.depth < 1) return null;
  const index = $from.index(0);
  const doc = editor.state.doc;
  if (index < 0 || index >= doc.childCount) return null;
  const block = doc.child(index);
  const before: JSONContent[] = [];
  const after: JSONContent[] = [];
  let at = 0;
  doc.forEach((node) => {
    if (at < index) before.push(node.toJSON());
    else if (at > index) after.push(node.toJSON());
    at += 1;
  });
  // The accelerator fires before ProseMirror inserts the space, so the
  // marker paragraph reads „##" at this instant. The marker is the command
  // itself: it is always removed, never the title and never the body.
  const marker = source === "accelerator" && block.type.name === "paragraph";
  if (block.type.name === "paragraph") {
    const title = marker ? "" : block.textContent;
    // A paragraph longer than the schema's title bound cannot become the
    // title without losing words. It falls back to the before-the-block
    // rule: the paragraph moves whole into the new scene, the panel's title
    // is the input. Nothing is truncated, nothing is lost.
    if (!marker && [...title].length > TITLE_MAX_LENGTH) {
      return {
        source,
        defaultTitle: "",
        restoreBody: "",
        before: serializeBlocks(before),
        after: serializeBlocks([block.toJSON(), ...after]),
        marker: false,
      };
    }
    return {
      source,
      defaultTitle: clampTitle(title),
      restoreBody: marker ? "" : serializeBlocks([block.toJSON()]),
      before: serializeBlocks(before),
      after: serializeBlocks(after),
      marker,
    };
  }
  // A list (or any other top-level block) splits BEFORE itself: the block
  // and everything after it belong to the new scene.
  return {
    source,
    defaultTitle: "",
    restoreBody: "",
    before: serializeBlocks(before),
    after: serializeBlocks([block.toJSON(), ...after]),
    marker: false,
  };
}

/**
 * Whether this text input is the `## ` accelerator: a space in an otherwise
 * empty top-level paragraph whose text is exactly `##`. Runs as a
 * ProseMirror `handleTextInput` prop, so it only sees real typing — a paste
 * or a drop goes through the clipboard bridge and can never open the
 * command (spec §6.2).
 */
export function isSplitAcceleratorInput(
  state: EditorState,
  from: number,
  to: number,
  text: string,
): boolean {
  if (text !== " " || from !== to) return false;
  if (from < 1 || from > state.doc.content.size) return false;
  const $from = state.doc.resolve(from);
  if ($from.depth !== 1) return false;
  if ($from.parent.type.name !== "paragraph") return false;
  return $from.parent.textContent === "##" && $from.parentOffset === $from.parent.content.size;
}

/** The title the panel's confirm carries, trimmed and clamped to the
 *  schema's bound. */
function normalizedTitle(title: string): string {
  return clampTitle(title.trim());
}

/**
 * Whether the split paragraph stays in the new scene's body: when the title
 * is cleared, and when the writer typed a title of their own over the one the
 * paragraph proposed — the paragraph was never the title then, so it must not
 * vanish. A marker, a non-paragraph block and an over-long paragraph have no
 * `restoreBody` and never restore. The panel's preview and the request share
 * this decision, so the promise and the write cannot diverge.
 */
function keepsSplitParagraph(draft: SceneSplitDraft, title: string): boolean {
  if (draft.marker || draft.restoreBody === "") return false;
  const trimmed = normalizedTitle(title);
  return trimmed === "" || trimmed !== normalizedTitle(draft.defaultTitle);
}

/** The new scene's body: the kept paragraph is restored verbatim (its marks,
 *  hard breaks and escaping intact) at the start of the new scene, then the
 *  tail follows; otherwise the tail alone moves. */
export function splitAfter(draft: SceneSplitDraft, title: string): string {
  if (!keepsSplitParagraph(draft, title)) return draft.after;
  return draft.after === "" ? draft.restoreBody : `${draft.restoreBody}\n\n${draft.after}`;
}

/** The preview sentence for THIS door and this title: the menu appends an
 *  empty scene after the current one, a cleared or replaced paragraph title
 *  keeps the paragraph as prose, and the caret split moves the tail. */
function previewKeyFor(draft: SceneSplitDraft, title: string): MessageKey {
  if (draft.source === "menu") return "writing.workspace.split.previewMenu";
  if (title.trim() === "") {
    return draft.restoreBody === ""
      ? "writing.workspace.split.preview"
      : "writing.workspace.split.previewEmptyTitle";
  }
  return keepsSplitParagraph(draft, title)
    ? "writing.workspace.split.previewCustomTitle"
    : "writing.workspace.split.preview";
}

/**
 * The non-modal confirmation panel. It is a real labelled dialog (the
 * reader hears the command and its consequence) but it does not trap focus:
 * the prose stays visible, Escape cancels, and the panel's own confirm is
 * the only write. Busy disables both doors — one request, one answer.
 */
export function SceneSplitPanel({
  draft,
  busy,
  error,
  onConfirm,
  onCancel,
}: {
  draft: SceneSplitDraft;
  busy: boolean;
  error: MessageKey | null;
  onConfirm: (title: string) => void;
  onCancel: () => void;
}) {
  const t = useTranslation();
  const inputId = useId();
  const [title, setTitle] = useState(() => clampTitle(draft.defaultTitle));
  const inputRef = useRef<HTMLInputElement | null>(null);
  const modifier = splitShortcutLabel();
  const trimmedTitle = title.trim();
  const previewTitle = trimmedTitle !== "" ? trimmedTitle : t("writing.workspace.split.titlePlaceholder");
  const previewKey = previewKeyFor(draft, title);

  // A fresh draft (a new command) starts from its own title and takes the
  // caret at the title field — the reader types the new scene's name.
  useEffect(() => {
    setTitle(clampTitle(draft.defaultTitle));
  }, [draft]);
  useEffect(() => {
    inputRef.current?.focus();
    inputRef.current?.select();
  }, []);

  return (
    <div
      role="dialog"
      aria-label={t("writing.workspace.split.title")}
      data-testid="scene-split-panel"
      className="mt-4 rounded-[var(--radius-control)] border border-border bg-panel p-3.5 font-sans shadow-card"
      onKeyDown={(event) => {
        if (event.key !== "Escape") return;
        event.preventDefault();
        event.stopPropagation();
        // Busy is the panel's disabled state; Escape must not close a
        // request that is already on the wire (its failure would be
        // invisible). The buttons are disabled for the same reason.
        if (busy) return;
        onCancel();
      }}
    >
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-eyebrow font-semibold uppercase tracking-wider text-primary">
          {t("writing.workspace.split.title")}
        </span>
        <span aria-hidden="true" className="font-mono text-eyebrow text-muted">
          <kbd className="rounded-[var(--radius-sm)] border border-border px-1">{modifier}</kbd> +
          <kbd className="rounded-[var(--radius-sm)] border border-border px-1">Shift</kbd> +
          <kbd className="rounded-[var(--radius-sm)] border border-border px-1">Enter</kbd>
        </span>
      </div>
      <p className="mt-1 text-meta text-muted">{t("writing.workspace.split.body")}</p>
      <form
        className="mt-3 space-y-2"
        onSubmit={(event) => {
          event.preventDefault();
          if (!busy) onConfirm(clampTitle(title));
        }}
      >
        <label htmlFor={inputId} className="block text-meta font-medium text-foreground">
          {t("writing.workspace.split.titleLabel")}
        </label>
        <input
          id={inputId}
          ref={inputRef}
          type="text"
          maxLength={TITLE_MAX_LENGTH}
          value={title}
          placeholder={t("writing.workspace.split.titlePlaceholder")}
          onChange={(event) => setTitle(clampTitle(event.target.value))}
          className={`w-full rounded-[var(--radius-sm)] border border-border bg-background px-2.5 py-1.5 text-meta text-foreground placeholder:text-muted ${FOCUS}`}
        />
        <p data-testid="scene-split-preview" className="text-eyebrow leading-snug text-muted">
          {t(previewKey, { title: previewTitle })}
        </p>
        {error !== null && (
          <p role="alert" data-testid="scene-split-error" className="text-eyebrow font-medium text-danger">
            {t(error)}
          </p>
        )}
        <div className="flex items-center gap-2 pt-0.5">
          <button
            type="submit"
            disabled={busy}
            className={`flex items-center gap-1 rounded-[var(--radius-sm)] bg-primary px-3 py-1 text-xs font-medium text-primary-foreground shadow-card transition-[opacity] hover:opacity-95 ${FOCUS} ${busy ? "cursor-not-allowed opacity-60" : ""}`}
          >
            {t(busy ? "writing.workspace.split.busy" : "writing.workspace.split.confirm")}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={onCancel}
            className={`rounded-[var(--radius-sm)] border border-border bg-panel px-2.5 py-1 text-xs font-medium text-muted transition-colors hover:text-foreground ${FOCUS} ${busy ? "cursor-not-allowed opacity-60" : ""}`}
          >
            {t("writing.workspace.split.cancel")}
          </button>
        </div>
      </form>
    </div>
  );
}
