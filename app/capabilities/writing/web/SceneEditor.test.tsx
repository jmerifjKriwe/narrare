// @vitest-environment jsdom
/**
 * The scene editor (W4 Task 12) — the TipTap prose surface that replaces the
 * read-only paragraphs: a real labelled textbox, the body's paragraphs with
 * the draft's drop cap on the first, and a plain-text storage contract (the
 * scene body is prose, not Markdown — paragraphs joined by a blank line,
 * hard breaks by a single newline, the same shape the read-only port drew
 * and the server's whitespace rule counts). Content initializes once per
 * scene; a switch remounts (the page keys it), never resets a live caret.
 *
 * Task 16 adds the ghost layer: the continuation's three faces at the scene
 * tail (KACHEL 7's streaming chrome, the light draft's pending preview with
 * the [Tab] keycap pill, KACHEL 8's corrected error face), the keyboard
 * contract (Tab accepts from the prose, Esc dismisses while the prose has
 * the floor; a foreground overlay owns it first, #1012) and the autosave
 * handoff (the insertion rides onChange, the one write path). The ghost's
 * hidden live region speaks at each transition — the stream's start and
 * the arrival — because a region mounted populated never speaks; the
 * preview and the streaming chip wear no role.
 *
 * The formatting wave's port (commit 3): the drafting round's floating
 * control over the selection (D1, the RAC toolbar), the keycaps and the
 * keyboard-focus tooltip (D2, row 7), the static list/divider row renamed
 * to its own group name (row 11, O3), the read-only note on a locked scene
 * (D6), zen's chromeless prose (`showControl={false}`) and the ghost's
 * drafted pending faces (D4) scoped by `scene-ghost-prose`.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
// Full-suite load: heavy editor surface; see WorkspacePage.test.tsx.
configure({ asyncUtilTimeout: 5000 });
import userEvent from "@testing-library/user-event";
import type { Editor } from "@tiptap/core";
import { useEffect, useState } from "react";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { canonicalize, SCENE_PROFILE_ID } from "@shell/lib/content";
import type { MessageKey } from "@shell/lib/i18n";
import { applyLocale } from "@shell/lib/locale";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de, merged } from "@shell/lib/test/catalogs";

import {
  buildSinkAccept,
  ghostTabAccepts,
  rewritePopoverTop,
  SceneEditor,
  sinkCreationFocusBlocked,
} from "./SceneEditor";
import { BAR_GAP } from "./sinkPlugin";
import { isSplitAcceleratorInput, modShortcutKey, splitDraftFromEditor, splitShortcutLabel } from "./SceneSplit";
import { sceneDocFromText, sceneTextFromDoc } from "./sceneDoc";
import { LeaveGuardDialog } from "./WorkspaceStates";
import { useAutosave, AUTOSAVE_DELAY_MS } from "./useAutosave";
import type { SinkProposal } from "./chat/chatSinkState";
import type { RewriteOutcome, RewriteRequest } from "./proposals";
import type { Continuation, ContinuationPhase, SinkController } from "./workspace";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

const api = apiMock();

// jsdom lays out nothing: ProseMirror reads Range rects when it scrolls a
// selection into view (the focus the streaming start and the acceptance
// command). Hand it the zeros the elements claim (the page test's own
// polyfill).
const zeroRect = { top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0, x: 0, y: 0 } as DOMRect;
Range.prototype.getClientRects = (): DOMRectList => [zeroRect] as unknown as DOMRectList;
Range.prototype.getBoundingClientRect = () => zeroRect;

beforeEach(() => {
  applyLocale("de");
});

afterEach(() => {
  cleanup();
});

/** Wait for the live instance (the editor mounts in an effect). */
async function editorOf(get: () => Editor | null): Promise<Editor> {
  await waitFor(() => {
    expect(get()).not.toBeNull();
  });
  return get() as Editor;
}

/** The document position just inside `text`, for placing the real caret. */
function textPosition(editor: Editor, text: string): number {
  let found = -1;
  editor.state.doc.descendants((node, at) => {
    if (found !== -1) return false;
    if (node.isText && node.text != null) {
      const index = node.text.indexOf(text);
      if (index !== -1) {
        found = at + index + 1;
        return false;
      }
    }
    return true;
  });
  if (found === -1) throw new Error(`text not found: ${text}`);
  return found;
}

describe("the canonical scene bridge — what the editor initializes from", () => {
  it("parses paragraphs, hard breaks, marks and thematic breaks", () => {
    const doc = sceneDocFromText("Erster Absatz.\n\n**Fett** und *kursiv*.\n\n---");
    const content = doc.content ?? [];
    expect(content[0]).toMatchObject({ type: "paragraph" });
    expect(content[1]).toMatchObject({ type: "paragraph" });
    expect(content[2]).toEqual({ type: "horizontalRule" });
  });

  it("serializes an unchanged document to identical bytes", () => {
    const body = "Erster Absatz.\n\n**Fett** und *kursiv*.\n\n---";
    expect(sceneTextFromDoc(sceneDocFromText(body))).toBe(body);
  });

  it("merges split text runs so the bytes do not depend on the document", () => {
    const doc = {
      type: "doc",
      content: [
        {
          type: "paragraph",
          content: [
            { type: "text", text: "bo", marks: [{ type: "bold" }] },
            { type: "text", text: "ld", marks: [{ type: "bold" }] },
          ],
        },
      ],
    };
    expect(sceneTextFromDoc(doc)).toBe("**bold**");
  });

  it("escapes literal markers so prose cannot become syntax", () => {
    expect(sceneTextFromDoc(sceneDocFromText("\\- not a list"))).toBe("\\- not a list");
    expect(sceneTextFromDoc(sceneDocFromText("\\*literal\\*"))).toBe("\\*literal\\*");
  });

  it("maps a bullet list to a bulletList of listItems", () => {
    const doc = sceneDocFromText("- eins\n- zwei");
    const list = doc.content?.[0];
    expect(list).toMatchObject({ type: "bulletList" });
    expect(list?.content).toHaveLength(2);
    expect(list?.content?.every((item) => item.type === "listItem")).toBe(true);
  });

  it("nests a list inside the listItem that holds it", () => {
    const doc = sceneDocFromText("- eins\n\n    - zwei\n- drei");
    const outer = doc.content?.[0];
    expect(outer?.content).toHaveLength(2);
    expect(outer?.content?.[0]?.content?.[1]?.type).toBe("bulletList");
    expect(outer?.content?.[0]?.content?.[1]?.content?.[0]?.type).toBe("listItem");
  });

  it("keeps an ordered list's start", () => {
    const doc = sceneDocFromText("3. eins\n4. zwei");
    expect(doc.content?.[0]).toMatchObject({ type: "orderedList", attrs: { start: 3 } });
  });

  it("round-trips bullet, ordered and nested lists byte for byte", () => {
    const bodies = [
      "- eins\n- zwei",
      "1. eins\n2. zwei",
      "3. eins\n4. zwei",
      "- eins\n\n    - zwei\n- drei",
      "- **fett** und *weich*",
      "-\n    - eins",
    ];
    for (const body of bodies) {
      expect(sceneTextFromDoc(sceneDocFromText(body))).toBe(body);
    }
  });

  it("pads an item whose first block is a list and round-trips the marker-alone form", () => {
    const doc = sceneDocFromText("- - eins");
    const item = doc.content?.[0]?.content?.[0];
    expect(item?.content?.[0]).toMatchObject({ type: "paragraph" });
    expect(item?.content?.[1]?.type).toBe("bulletList");
    expect(sceneTextFromDoc(doc)).toBe("-\n    - eins");
  });
});

describe("the editing surface", () => {
  it("is a real labelled multiline textbox wearing the live prose class", async () => {
    render(<SceneEditor body="Ein Satz." onChange={() => {}} label="Szenenprosa" />);
    await screen.findByRole("textbox", { name: "Szenenprosa" });
    await waitFor(() => expect(screen.getByRole("textbox").textContent).toBe("Ein Satz."));
    const box = screen.getByRole("textbox");
    expect(box.getAttribute("aria-multiline")).toBe("true");
    expect(box.closest(".workspace-prose-live")).not.toBeNull();
  });

  it("renders the body's paragraphs, the first under the drop cap", async () => {
    render(
      <SceneEditor body={"Erster Absatz.\n\nZweiter Absatz."} onChange={() => {}} label="Prosa" />,
    );
    await screen.findByRole("textbox");
    await waitFor(() => expect(screen.getByRole("textbox").querySelectorAll("p")).toHaveLength(2));
    const box = screen.getByRole("textbox");
    const paragraphs = box.querySelectorAll("p");
    expect(paragraphs[0]!.textContent).toBe("Erster Absatz.");
    expect(paragraphs[1]!.textContent).toBe("Zweiter Absatz.");
    // The drop cap is the wrapper's first-paragraph rule (globals.css).
    expect(box.className).toContain("ProseMirror");
  });

  it("an empty body keeps the surface honest — one empty paragraph", async () => {
    render(<SceneEditor body="" onChange={() => {}} label="Prosa" />);
    await screen.findByRole("textbox");
    await waitFor(() => expect(screen.getByRole("textbox").querySelectorAll("p")).toHaveLength(1));
    expect(screen.getByRole("textbox").textContent).toBe("");
  });

  it("every edit emits the whole body as plain prose — paragraphs by blank line", async () => {
    const onChange = vi.fn();
    let instance: Editor | null = null;
    render(
      <SceneEditor
        body="Alt."
        onChange={onChange}
        label="Prosa"
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const editor = await editorOf(() => instance);
    expect(onChange).not.toHaveBeenCalled();
    editor.commands.insertContentAt(
      { from: 0, to: editor.state.doc.content.size },
      "<p>Neu eins.</p><p>Neu zwei.</p>",
    );
    expect(onChange).toHaveBeenLastCalledWith("Neu eins.\n\nNeu zwei.");
  });

  it("a hard break serializes as a single newline, not a paragraph gap", async () => {
    const onChange = vi.fn();
    let instance: Editor | null = null;
    render(
      <SceneEditor
        body="Alt."
        onChange={onChange}
        label="Prosa"
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const editor = await editorOf(() => instance);
    editor.commands.insertContentAt(
      { from: 0, to: editor.state.doc.content.size },
      "<p>Zeile eins<br>Zeile zwei</p>",
    );
    expect(onChange).toHaveBeenLastCalledWith("Zeile eins\nZeile zwei");
  });

  it("edits a stored list without flattening it back into paragraphs", async () => {
    const onChange = vi.fn();
    let instance: Editor | null = null;
    render(
      <SceneEditor
        body={"- eins\n- zwei"}
        onChange={onChange}
        label="Prosa"
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const box = await screen.findByRole("textbox");
    await waitFor(() => expect(box.querySelectorAll("li")).toHaveLength(2));
    const editor = await editorOf(() => instance);
    act(() => {
      editor.chain().focus("end").insertContent(" Drei").run();
    });
    await waitFor(() => expect(onChange).toHaveBeenLastCalledWith("- eins\n- zwei Drei"));
    expect(box.querySelectorAll("li")).toHaveLength(2);
  });

  it("initializes once — a body prop change does not reset the live document", async () => {
    const onChange = vi.fn();
    const { rerender } = render(
      <SceneEditor body="Erst." onChange={onChange} label="Prosa" />,
    );
    await screen.findByRole("textbox");
    await waitFor(() => expect(screen.getByRole("textbox").textContent).toBe("Erst."));
    // The cache refetch after a save hands the saved body back; the editor
    // keeps its own live content (the page keys it per scene for a swap).
    rerender(<SceneEditor body="Erst." onChange={onChange} label="Prosa" />);
    expect(screen.getByRole("textbox").textContent).toBe("Erst.");
    expect(onChange).not.toHaveBeenCalled();
  });

  it("a scene switch remounts with the new body — the content swap", async () => {
    const { rerender } = render(
      <SceneEditor key="s1" body="Szene eins." onChange={() => {}} label="Prosa" />,
    );
    await screen.findByRole("textbox");
    await waitFor(() => expect(screen.getByRole("textbox").textContent).toBe("Szene eins."));
    // The page keys the editor by scene id: a new key is a new document.
    rerender(<SceneEditor key="s2" body="Szene zwei." onChange={() => {}} label="Prosa" />);
    await waitFor(() => expect(screen.getByRole("textbox").textContent).toBe("Szene zwei."));
  });

  it("carries the manuscript's language on its prose", async () => {
    const { container } = render(
      <SceneEditor body="Text" onChange={vi.fn()} label="Scene" language="ja" />,
    );
    await waitFor(() =>
      expect(container.querySelector(".ProseMirror")?.getAttribute("lang")).toBe("ja"),
    );
  });

  it("leaves the prose to the interface's language when the manuscript names none", async () => {
    const { container, rerender } = render(
      <SceneEditor body="Text" onChange={vi.fn()} label="Scene" language="ja" />,
    );
    await waitFor(() => expect(container.querySelector(".ProseMirror")?.getAttribute("lang")).toBe("ja"));

    rerender(<SceneEditor body="Text" onChange={vi.fn()} label="Scene" language={null} />);
    await waitFor(() =>
      expect(container.querySelector(".ProseMirror")?.hasAttribute("lang")).toBe(false),
    );
  });
});

// --- The editable seam (the Codacy swap-window fix) -------------------------
//
// The zen swap's transition window (flush → invalidate → refetch → swap)
// locks the LIVE editor: keystrokes in that window would die with the
// unmount (the refetched body predates them). The lock is TipTap's own
// editability — contenteditable flips, ProseMirror gates the edit events —
// and lifts on the same instance, never a remount.

describe("the editable seam — the swap window's lock", () => {
  it("editable=false locks the live prose — keystrokes blocked, no onChange; the lift restores editing", async () => {
    const onChange = vi.fn();
    const { rerender } = render(<SceneEditor body="Ein Satz." onChange={onChange} label="Prosa" />);
    const box = await screen.findByRole("textbox");
    await waitFor(() => expect(box.textContent).toBe("Ein Satz."));
    expect(box.getAttribute("contenteditable")).toBe("true");
    // ARIA's default for a textbox is not read-only: the attribute is
    // absent while the prose edits, and only the lock writes it.
    expect(box.getAttribute("aria-readonly")).toBe(null);
    // The writer's seat is live when the window opens — the lock falls on
    // the focused editor, exactly as the page's transition does.
    box.focus();
    rerender(<SceneEditor body="Ein Satz." onChange={onChange} label="Prosa" editable={false} />);
    await waitFor(() => expect(box.getAttribute("contenteditable")).toBe("false"));
    expect(box.getAttribute("aria-readonly")).toBe("true");
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    await user.keyboard(" Mehr.");
    expect(box.textContent).toBe("Ein Satz.");
    expect(onChange).not.toHaveBeenCalled();
    // The lift: the SAME instance edits again — no remount, no body reset.
    rerender(<SceneEditor body="Ein Satz." onChange={onChange} label="Prosa" editable />);
    await waitFor(() => expect(box.getAttribute("contenteditable")).toBe("true"));
    expect(box.getAttribute("aria-readonly")).toBe(null);
    await user.keyboard(" Mehr.");
    expect(box.textContent).toContain("Mehr.");
    expect(onChange).toHaveBeenCalled();
  });

  it("a locked prose refuses the ghost's Tab acceptance — the proposal stands for the next face", async () => {
    const onChange = vi.fn();
    const dismiss = vi.fn();
    let instance: Editor | null = null;
    const continuation: Continuation = {
      phase: "pending",
      text: "Der Vorschlag steht.",
      errorCode: null,
      start: () => {},
      dismiss,
      retry: () => {},
    };
    const { rerender } = render(
      <SceneEditor
        body="Der Nebel kam vom See."
        onChange={onChange}
        label="Prosa"
        continuation={continuation}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const box = await screen.findByRole("textbox");
    await waitFor(() => expect(box.textContent).toContain("Der Nebel kam vom See."));
    const editor = await editorOf(() => instance);
    act(() => {
      editor.commands.focus("end");
    });
    expect(ghostTabAccepts(editor.state)).toBe(true);
    rerender(
      <SceneEditor
        body="Der Nebel kam vom See."
        onChange={onChange}
        label="Prosa"
        continuation={continuation}
        editable={false}
      />,
    );
    await waitFor(() => expect(box.getAttribute("contenteditable")).toBe("false"));
    fireEvent.keyDown(box, { key: "Tab" });
    // The acceptance would insert words the unmount drops — it waits.
    expect(onChange).not.toHaveBeenCalled();
    expect(dismiss).not.toHaveBeenCalled();
    expect(screen.getByTestId("ghost-preview").textContent).toContain("Der Vorschlag steht.");
  });
});

// --- The ghost layer (W4 Task 16) ------------------------------------------

const GHOST_TEXT = "Der Nebel hob sich vom See und legte sich über die Straße.";
const BODY = "Der Nebel kam von See.";

/** The continuation as a stateful stand-in: dismiss rests the ghost at idle
 *  exactly as the hook does, so the keyboard legs see the real precedence.
 *  onPhase hands the test the setter — the transition legs drive the real
 *  streaming→pending handoff and the idle→streaming start, never a
 *  mounted shortcut. */
function GhostHarness({
  body = BODY,
  initialPhase = "pending" as ContinuationPhase,
  text = GHOST_TEXT,
  errorCode = "network",
  onChange = () => {},
  onDismiss,
  onRetry,
  onPhase,
  guard = false,
  onStay = () => {},
  overlayOpen = false,
  onReady,
}: {
  body?: string;
  initialPhase?: ContinuationPhase;
  text?: string;
  errorCode?: string | null;
  onChange?: (body: string) => void;
  onDismiss?: () => void;
  onRetry?: () => void;
  onPhase?: (setPhase: (phase: ContinuationPhase) => void) => void;
  guard?: boolean;
  onStay?: () => void;
  overlayOpen?: boolean;
  onReady?: (editor: Editor | null) => void;
}) {
  const [phase, setPhase] = useState<ContinuationPhase>(initialPhase);
  useEffect(() => {
    onPhase?.(setPhase);
  }, [onPhase]);
  const continuation: Continuation = {
    phase,
    text,
    errorCode: phase === "error" ? errorCode : null,
    start: () => setPhase("streaming"),
    dismiss: () => {
      onDismiss?.();
      setPhase("idle");
    },
    retry: () => {
      onRetry?.();
      setPhase("streaming");
    },
  };
  return (
    <>
      <SceneEditor
        body={body}
        onChange={onChange}
        label="Szenenprosa"
        continuation={continuation}
        overlayOpen={overlayOpen}
        {...(onReady !== undefined ? { onReady } : {})}
      />
      {guard && <LeaveGuardDialog onStay={onStay} onDiscard={() => {}} />}
    </>
  );
}

/** The floating bar's toggles carry the label alone as their accessible
 *  name — the serif glyph and the keycap are aria-hidden (the shortcut's
 *  name is `aria-keyshortcuts`'s own). The static block row keeps the lists
 *  wave's glyph names, part of the accessible name so axe's
 *  label-content-name-mismatch rule sees the rendered text. */
const BLOCK_GLYPHS = {
  bulletList: "•",
  orderedList: "1.",
  divider: "—",
} as const;

function blockToolName(key: keyof typeof BLOCK_GLYPHS): string {
  return `${catalogText(de, `writing.workspace.editor.${key}`)}: ${BLOCK_GLYPHS[key]}`;
}

/** The keycap the toggles draw: the platform label, spaced as the states
 *  sheets draw it (`Strg + I` there — the app's established helper spells
 *  it `Ctrl` in the German UI, as the ghost pill already does). */
const keycap = (key: "B" | "I") => `${splitShortcutLabel()} + ${key}`;

/** The shell's stylesheet, read at run time from the test file's own path —
 *  the drafted faces' one home (tokens only). jsdom computes no stylesheet,
 *  so the pending ghost's face pin reads the rules the browser will apply. */
const FACES_CSS = readFileSync(
  resolve(import.meta.dirname ?? ".", "../../../../web/globals.css"),
  "utf8",
);

describe("the floating formatting control — the drafting round's port", () => {
  it("is a named toolbar that floats over a selection", async () => {
    let instance: Editor | null = null;
    render(
      <SceneEditor
        body="Ein Satz."
        onChange={() => {}}
        label="Prosa"
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    const barName = catalogText(de, "writing.workspace.editor.formatting");
    const rowName = catalogText(de, "writing.workspace.editor.blockFormatting");
    // Empty caret: the floating bar is away; the static list/divider row
    // answers to its own name, so the two bars never share one (row 11 —
    // the catalogs decide, the drafts disagreed).
    expect(screen.queryByRole("toolbar", { name: barName })).toBeNull();
    const row = screen.getByRole("group", { name: rowName });
    for (const key of ["bulletList", "orderedList", "divider"] as const) {
      expect(within(row).getByRole("button", { name: blockToolName(key) })).toBeTruthy();
    }
    // A non-empty selection floats the bar above it. jsdom lays out
    // nothing, so the placement itself is the E2E leg's bounding-box proof.
    act(() => {
      editor.commands.setTextSelection({ from: 1, to: 4 });
    });
    const bar = screen.getByRole("toolbar", { name: barName });
    expect(within(bar).getByRole("button", { name: catalogText(de, "writing.workspace.editor.bold") })).toBeTruthy();
    expect(within(bar).getByRole("button", { name: catalogText(de, "writing.workspace.editor.italic") })).toBeTruthy();
    // The caret collapses: the bar leaves, the row stays.
    act(() => {
      editor.commands.setTextSelection(1);
    });
    await waitFor(() => expect(screen.queryByRole("toolbar", { name: barName })).toBeNull());
    expect(screen.getByRole("group", { name: rowName })).toBeTruthy();
  });

  it("the bar hides when the selection leaves the prose scroll region — scroll-back restores it", async () => {
    // HeyDeer finding 3's fix: the seat is viewport geometry, but the bar
    // must never leave the region that owns the selection — a selection
    // scrolled out of the stage's visible bounds hides the bar instead of
    // letting it linger over the ribbon and intercept clicks. The seat
    // listener rides the standing selection (not the anchor): the scroll
    // that hides the bar must not retire the listener that scrolling back
    // needs — both transitions ride dispatched scroll events, no editor
    // transaction in sight.
    let instance: Editor | null = null;
    render(
      <SceneEditor
        body="Ein Satz."
        onChange={() => {}}
        label="Prosa"
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const box = await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    const barName = catalogText(de, "writing.workspace.editor.formatting");
    act(() => {
      editor.commands.setTextSelection({ from: 1, to: 4 });
    });
    // In region (jsdom's zero rects put the seat inside the prose's own
    // bounds, the region fallback): the bar stands.
    expect(screen.getByRole("toolbar", { name: barName })).toBeTruthy();
    // Mock the region's rect below the selection's viewport position, then
    // scroll: the seat reads outside the visible bounds, the bar hides.
    const regionSpy = vi.spyOn(box, "getBoundingClientRect").mockReturnValue({
      top: 500,
      bottom: 600,
      left: 0,
      right: 400,
      width: 400,
      height: 100,
      x: 0,
      y: 500,
      toJSON: () => ({}),
    } as DOMRect);
    act(() => {
      window.dispatchEvent(new Event("scroll"));
    });
    await waitFor(() => expect(screen.queryByRole("toolbar", { name: barName })).toBeNull());
    // Scroll back into the region: the listener still rides the standing
    // selection, so the seat re-reads in range and the bar returns — no
    // editor transaction fired.
    regionSpy.mockRestore();
    act(() => {
      window.dispatchEvent(new Event("scroll"));
    });
    await waitFor(() => expect(screen.getByRole("toolbar", { name: barName })).toBeTruthy());
  });

  it("the bar's rendered top stays inside the region — a boundary seat hides it", async () => {
    // HeyDeer second review (Low): the seat check alone passes a selection
    // 5px below the region's top while the bar renders at seat − gap −
    // height — its whole face above the region, over the ribbon. The
    // mounted bar's own bounds belong to the seat: a rendered top above the
    // region's top hides the bar, and scrolling back re-runs the seat logic
    // under the standing-eligibility listener.
    let instance: Editor | null = null;
    render(
      <SceneEditor
        body="Ein Satz."
        onChange={() => {}}
        label="Prosa"
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const box = await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    const barName = catalogText(de, "writing.workspace.editor.formatting");
    const viewportRect = (top: number, height: number): DOMRect =>
      ({
        top,
        bottom: top + height,
        left: 0,
        right: 400,
        width: 400,
        height,
        x: 0,
        y: top,
        toJSON: () => ({}),
      }) as DOMRect;
    // Region top 0; the seat 5px below it — the boundary the seat check
    // alone cannot judge. ProseMirror reads the seat through a Range, so
    // both Range rects carry the mock.
    const regionSpy = vi
      .spyOn(box, "getBoundingClientRect")
      .mockReturnValue(viewportRect(0, 600));
    const rangeRectSpy = vi
      .spyOn(Range.prototype, "getBoundingClientRect")
      .mockReturnValue(viewportRect(5, 15));
    const rangeRectsSpy = vi
      .spyOn(Range.prototype, "getClientRects")
      .mockReturnValue([viewportRect(5, 15)] as unknown as DOMRectList);
    act(() => {
      editor.commands.setTextSelection({ from: 1, to: 4 });
    });
    // First appearance: no measured height yet, the seat check stands in —
    // the bar mounts and measures itself.
    await waitFor(() => expect(screen.getByRole("toolbar", { name: barName })).toBeTruthy());
    const barSpy = vi
      .spyOn(screen.getByTestId("floating-format-bar"), "getBoundingClientRect")
      .mockReturnValue(viewportRect(-43, 38));
    try {
      act(() => {
        window.dispatchEvent(new Event("scroll"));
      });
      // The measured rendered top sits above the region: the bar hides.
      await waitFor(() => expect(screen.queryByRole("toolbar", { name: barName })).toBeNull());
      // The same boundary geometry keeps it hidden — no measurement loop.
      act(() => {
        window.dispatchEvent(new Event("scroll"));
      });
      expect(screen.queryByRole("toolbar", { name: barName })).toBeNull();
      // The seat moves comfortably inside: the scroll re-seat restores the
      // bar — with room for its full rendered face.
      rangeRectSpy.mockReturnValue(viewportRect(60, 15));
      rangeRectsSpy.mockReturnValue([viewportRect(60, 15)] as unknown as DOMRectList);
      act(() => {
        window.dispatchEvent(new Event("scroll"));
      });
      await waitFor(() => expect(screen.getByRole("toolbar", { name: barName })).toBeTruthy());
    } finally {
      regionSpy.mockRestore();
      rangeRectSpy.mockRestore();
      rangeRectsSpy.mockRestore();
      barSpy.mockRestore();
    }
  });

  it("the toggles carry names, keycaps and pressed state", async () => {
    const onChange = vi.fn();
    let instance: Editor | null = null;
    render(
      <SceneEditor
        body="Ein Satz."
        onChange={onChange}
        label="Prosa"
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    act(() => {
      editor.commands.setTextSelection({ from: 1, to: 4 });
    });
    const bar = screen.getByRole("toolbar", { name: catalogText(de, "writing.workspace.editor.formatting") });
    const bold = within(bar).getByRole("button", { name: catalogText(de, "writing.workspace.editor.bold") });
    const italic = within(bar).getByRole("button", { name: catalogText(de, "writing.workspace.editor.italic") });
    expect(bold.getAttribute("aria-pressed")).toBe("false");
    // D2: the shortcut rides `aria-keyshortcuts`, the platform-correct
    // modifier token; the drafted keycap sits on the toggle as visible
    // decoration.
    expect(bold.getAttribute("aria-keyshortcuts")).toBe("Control+B");
    expect(italic.getAttribute("aria-keyshortcuts")).toBe("Control+I");
    // The tooltip is the toggle's own description (the ARIA tooltip pattern).
    expect(bold.getAttribute("aria-describedby")).toBe("editor-format-bold-tip");
    expect(italic.getAttribute("aria-describedby")).toBe("editor-format-italic-tip");
    expect(within(bold).getByText(keycap("B"))).toBeTruthy();
    expect(within(italic).getByText(keycap("I"))).toBeTruthy();
    // Row 7 (owner decision 2026-12-04): the tooltip ships as drawn —
    // composed from the catalog label and the keycap, shown on
    // focus-visible (the keyboard itself is the E2E leg's proof).
    expect(
      within(bar).getByRole("tooltip", {
        name: `${catalogText(de, "writing.workspace.editor.bold")} (${keycap("B")})`,
      }),
    ).toBeTruthy();
    expect(
      within(bar).getByRole("tooltip", {
        name: `${catalogText(de, "writing.workspace.editor.italic")} (${keycap("I")})`,
      }),
    ).toBeTruthy();
    // The click toggles the mark over the selection and emits canonical text.
    fireEvent.click(italic);
    await waitFor(() => expect(italic.getAttribute("aria-pressed")).toBe("true"));
    await waitFor(() => expect(onChange).toHaveBeenLastCalledWith("*Ein* Satz."));
    fireEvent.click(bold);
    await waitFor(() => expect(bold.getAttribute("aria-pressed")).toBe("true"));
    await waitFor(() => expect(onChange).toHaveBeenLastCalledWith("__*Ein*__ Satz."));
  });

  it("the pressed state follows the caret", async () => {
    let instance: Editor | null = null;
    render(
      <SceneEditor
        body="**Fett** und *kursiv*."
        onChange={() => {}}
        label="Prosa"
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    const bold = () =>
      within(screen.getByRole("toolbar", { name: catalogText(de, "writing.workspace.editor.formatting") })).getByRole(
        "button",
        { name: catalogText(de, "writing.workspace.editor.bold") },
      );
    const italic = () =>
      within(screen.getByRole("toolbar", { name: catalogText(de, "writing.workspace.editor.formatting") })).getByRole(
        "button",
        { name: catalogText(de, "writing.workspace.editor.italic") },
      );
    /** The selection over `text`'s first match: textPosition stands after
     *  the match's first character, so the span reaches back over it. */
    const selectMatch = (text: string) => {
      const afterFirst = textPosition(editor, text);
      act(() => {
        editor.commands.setTextSelection({
          from: afterFirst - 1,
          to: afterFirst - 1 + text.length,
        });
      });
    };
    // The selection stands inside the strong span: bold pressed, italic not.
    selectMatch("Fett");
    await waitFor(() => expect(bold().getAttribute("aria-pressed")).toBe("true"));
    expect(italic().getAttribute("aria-pressed")).toBe("false");
    // The selection moves to the italic span: the faces follow.
    selectMatch("kursiv");
    await waitFor(() => expect(italic().getAttribute("aria-pressed")).toBe("true"));
    expect(bold().getAttribute("aria-pressed")).toBe("false");
    // The selection moves to unmarked words: both release.
    selectMatch("und");
    await waitFor(() => expect(bold().getAttribute("aria-pressed")).toBe("false"));
    expect(italic().getAttribute("aria-pressed")).toBe("false");
  });

  it("a zen swap's transient lock shows neither note nor chrome", async () => {
    // The workspace rides `editable={!zenBusy}`: during the swap window the
    // prose locks, but that lock is not a SCENE lock — no read-only note
    // flashes, and the chrome stays away (the bar by its own gate, the row
    // with it). The note is the confirmed split's face (D6).
    render(<SceneEditor body="Ein Satz." onChange={() => {}} label="Prosa" editable={false} />);
    await screen.findByRole("textbox");
    expect(screen.queryByRole("toolbar")).toBeNull();
    expect(screen.queryByRole("group", { name: catalogText(de, "writing.workspace.editor.blockFormatting") })).toBeNull();
    expect(screen.queryByTestId("editor-read-only-note")).toBeNull();
  });

  it("the read-only note and the static row's name exist in every catalog", () => {
    for (const locale of ["en", "de", "fr"] as const) {
      expect(catalogText(merged[locale], "writing.workspace.editor.readOnly"), `${locale}/readOnly`).toBeTruthy();
      expect(
        catalogText(merged[locale], "writing.workspace.editor.blockFormatting"),
        `${locale}/blockFormatting`,
      ).toBeTruthy();
    }
  });

  it("zen shows no formatting chrome in all three presets", async () => {
    const onChange = vi.fn();
    // ZenMode passes `showControl={false}` — its preset state defaults to
    // paragraph (ZenMode.tsx:146) — and the drafts draw no formatting in
    // zen: no floating bar, no static row, for every preset.
    for (const preset of ["paragraph", "sentence", "normal"] as const) {
      const { unmount } = render(
        <SceneEditor
          body="Ein Satz."
          onChange={onChange}
          label="Prosa"
          showControl={false}
          focus={preset}
        />,
      );
      await screen.findByRole("textbox");
      expect(screen.queryByRole("toolbar")).toBeNull();
      expect(screen.queryByRole("group", { name: catalogText(de, "writing.workspace.editor.blockFormatting") })).toBeNull();
      unmount();
    }
    // The marks keep their keyboard doors without the chrome (the owner's
    // shortcuts-only decision for the room).
    let instance: Editor | null = null;
    render(
      <SceneEditor
        body="Ein Satz."
        onChange={onChange}
        label="Prosa"
        showControl={false}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const box = await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    box.focus();
    act(() => {
      editor.commands.selectAll();
    });
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    await user.keyboard("{Control>}b{/Control}");
    await waitFor(() => expect(onChange).toHaveBeenLastCalledWith("**Ein Satz.**"));
  });

  it("the pending ghost wears the drafted faces", async () => {
    render(<GhostHarness text="*Still* war es — und dann das **Signal**." />);
    await screen.findByRole("textbox");
    const preview = screen.getByTestId("ghost-preview");
    // The faces scope under the preview's own class, so the rules cannot
    // reach the accepted prose (D4: after Tab the normal faces apply).
    const prose = preview.querySelector(".scene-ghost-prose");
    expect(prose).not.toBeNull();
    expect(prose?.querySelector("em")?.textContent).toBe("Still");
    expect(prose?.querySelector("strong")?.textContent).toBe("Signal");
    // The drafted faces themselves: em upright inside the italic voice,
    // strong the heavier italic (600) — and the combined span 600 italic in
    // both nest orders. The honest cascade facts: the reset's selector
    // names the bare em only (it must not claim the strong-outer inner em),
    // and the combined rule outranks the reset on specificity (0,1,2 over
    // 0,1,1) — that, not source order, is what keeps the inner em at 600
    // italic. jsdom computes no stylesheet, so the pin reads the shell's
    // stylesheet — the one home of the faces (the browser-side pin is the
    // continuation leg's computed styles).
    const css = FACES_CSS;
    const emReset = css.search(/\.scene-ghost-prose em\s*\{[^}]*font-style:\s*normal/);
    expect(emReset).toBeGreaterThan(-1);
    const resetBlock = css.slice(emReset, css.indexOf("}", emReset) + 1);
    expect(resetBlock.startsWith(".scene-ghost-prose em {")).toBe(true);
    expect(resetBlock).not.toContain("strong em");
    expect(
      css.search(
        /\.scene-ghost-prose strong\s*\{[^}]*font-style:\s*italic[^}]*font-weight:\s*600/,
      ),
    ).toBeGreaterThan(-1);
    expect(
      css.search(
        /\.scene-ghost-prose strong em,\s*\.scene-ghost-prose em strong\s*\{[^}]*font-style:\s*italic[^}]*font-weight:\s*600/,
      ),
    ).toBeGreaterThan(-1);
  });

  it("the streaming ghost keeps the tolerant literal-asterisk projection", async () => {
    render(<GhostHarness initialPhase="streaming" text="*Mira bleibt" />);
    await screen.findByRole("textbox");
    // The stream's opener has no closer yet: the tolerant projection keeps
    // it as the literal character (O2 — no parsing change, no hidden mark).
    expect(screen.getByTestId("ghost-preview").textContent).toContain("*Mira bleibt");
  });

  it("toggles bold over a selection and emits canonical text", async () => {
    const onChange = vi.fn();
    let instance: Editor | null = null;
    render(
      <SceneEditor
        body="Ein Satz."
        onChange={onChange}
        label="Prosa"
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    act(() => {
      editor.commands.setTextSelection({ from: 1, to: 4 });
    });
    fireEvent.click(
      screen.getByRole("button", { name: catalogText(de, "writing.workspace.editor.bold") }),
    );
    await waitFor(() => expect(onChange).toHaveBeenCalledWith("**Ein** Satz."));
  });

  it("turns a paragraph into a bullet list and emits canonical markers", async () => {
    const onChange = vi.fn();
    let instance: Editor | null = null;
    render(
      <SceneEditor
        body="Ein Satz."
        onChange={onChange}
        label="Prosa"
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    act(() => {
      editor.commands.setTextSelection(1);
    });
    const button = screen.getByRole("button", {
      name: blockToolName("bulletList"),
    });
    expect(button.getAttribute("aria-pressed")).toBe("false");
    expect(button.getAttribute("aria-keyshortcuts")).toBe("Control+Shift+8");
    fireEvent.click(button);
    await waitFor(() => expect(onChange).toHaveBeenCalledWith("- Ein Satz."));
    expect(button.getAttribute("aria-pressed")).toBe("true");
  });

  it("turns a paragraph into an ordered list and emits canonical markers", async () => {
    const onChange = vi.fn();
    let instance: Editor | null = null;
    render(
      <SceneEditor
        body="Ein Satz."
        onChange={onChange}
        label="Prosa"
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    act(() => {
      editor.commands.setTextSelection(1);
    });
    const button = screen.getByRole("button", {
      name: blockToolName("orderedList"),
    });
    expect(button.getAttribute("aria-pressed")).toBe("false");
    expect(button.getAttribute("aria-keyshortcuts")).toBe("Control+Shift+7");
    fireEvent.click(button);
    await waitFor(() => expect(onChange).toHaveBeenCalledWith("1. Ein Satz."));
    expect(button.getAttribute("aria-pressed")).toBe("true");
  });

  it("enables exactly the scene profile's nodes and marks", async () => {
    let instance: Editor | null = null;
    render(
      <SceneEditor
        body=""
        onChange={() => {}}
        label="Prosa"
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    expect(editor.schema.marks.bold).toBeDefined();
    expect(editor.schema.marks.italic).toBeDefined();
    expect(editor.schema.nodes.horizontalRule).toBeDefined();
    expect(editor.schema.nodes.bulletList).toBeDefined();
    expect(editor.schema.nodes.orderedList).toBeDefined();
    expect(editor.schema.nodes.listItem).toBeDefined();
    // The profile's exclusions stay out of the schema, so paste cannot add them.
    expect(editor.schema.nodes.heading).toBeUndefined();
    expect(editor.schema.nodes.blockquote).toBeUndefined();
    expect(editor.schema.nodes.codeBlock).toBeUndefined();
    expect(editor.schema.marks.code).toBeUndefined();
    expect(editor.schema.marks.link).toBeUndefined();
  });
});

describe("the ghost's streaming face — KACHEL 7", () => {
  it("the Narratrix chip pulses over the accumulating preview, outside the document", async () => {
    render(<GhostHarness initialPhase="streaming" text="Der Nebel hob sich " />);
    await screen.findByRole("textbox");
    const ghost = screen.getByTestId("ghost-preview");
    // #900: the chip is visual chrome, not a live region — it mounts
    // populated, and a live region speaks changes only. The hidden arrival
    // region is the voice, and it stands empty on this mounted face.
    expect(ghost.querySelector('[role="status"]')).toBeNull();
    expect(screen.getByTestId("ghost-announcement").textContent).toBe("");
    expect(ghost.textContent).toContain("Der Nebel hob sich");
    // The preview is italic and wears the writing area's ink (the /70 draft
    // tone fails the AA floor on both themes — the ink rides full strength,
    // the wash carries the softness; the amber pill's own discipline).
    const preview = ghost.querySelector("p");
    expect(preview?.className).toContain("italic");
    expect(preview?.className).toContain("text-area-writing");
    // The ghost is NOT the scene's words: the textbox holds the body alone.
    expect(screen.getByRole("textbox").textContent).toBe(BODY);
  });

  it("the streaming start moves the caret to the prose — Tab's seat", async () => {
    render(<GhostHarness initialPhase="streaming" />);
    const box = await screen.findByRole("textbox");
    await waitFor(() => expect(document.activeElement).toBe(box));
  });
});

describe("the ghost's pending face — the light draft's preview + keycap pill", () => {
  it("stands at the tail with the [Tab] pill at the seat, outside the document", async () => {
    let instance: Editor | null = null;
    render(
      <GhostHarness
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    act(() => {
      editor.commands.focus("end");
    });
    const ghost = screen.getByTestId("ghost-preview");
    expect(ghost.textContent).toContain(GHOST_TEXT);
    const pill = screen.getByRole("button", { name: /Vorschlag übernehmen/ });
    expect(pill.textContent).toContain("Tab");
    expect(pill.getAttribute("aria-keyshortcuts")).toBe("Tab Control+Enter");
    expect(screen.getByRole("textbox").textContent).toBe(BODY);
  });

  it("the pill accepts: the proposal joins the tail as a new paragraph", async () => {
    const onChange = vi.fn();
    const onDismiss = vi.fn();
    render(<GhostHarness onChange={onChange} onDismiss={onDismiss} />);
    await screen.findByRole("textbox");
    fireEvent.click(screen.getByRole("button", { name: /Vorschlag übernehmen/ }));
    expect(onDismiss).toHaveBeenCalled();
    expect(onChange).toHaveBeenLastCalledWith(`${BODY}\n\n${GHOST_TEXT}`);
    expect(screen.getByRole("textbox").textContent).toBe(BODY + GHOST_TEXT);
    expect(screen.queryByTestId("ghost-preview")).toBeNull();
  });

  it("Tab at the end of the last top-level paragraph accepts — the keyboard's own door", async () => {
    const onChange = vi.fn();
    let instance: Editor | null = null;
    render(
      <GhostHarness
        onChange={onChange}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const box = await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    act(() => {
      editor.commands.focus("end");
    });
    fireEvent.keyDown(box, { key: "Tab" });
    expect(onChange).toHaveBeenLastCalledWith(`${BODY}\n\n${GHOST_TEXT}`);
    expect(screen.queryByTestId("ghost-preview")).toBeNull();
  });

  it("Tab inside a list item does not accept — the list indents", async () => {
    const onChange = vi.fn();
    let instance: Editor | null = null;
    render(
      <GhostHarness
        body={"- eins\n- zwei"}
        onChange={onChange}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const box = await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    act(() => {
      editor.commands.setTextSelection(textPosition(editor, "zwei"));
    });
    await waitFor(() => expect(ghostTabAccepts(editor.state)).toBe(false));
    fireEvent.keyDown(box, { key: "Tab" });
    // The indent is an edit, not an acceptance: the ghost's proposal stays
    // out of the document and its preview keeps standing.
    await waitFor(() => expect(onChange).toHaveBeenLastCalledWith("- eins\n\n    - zwei"));
    expect(onChange).not.toHaveBeenCalledWith(expect.stringContaining(GHOST_TEXT));
    expect(screen.getByTestId("ghost-preview")).not.toBeNull();
    // The list item sinks under the item above it — a real nested list.
    await waitFor(() => expect(box.querySelectorAll("ul")).toHaveLength(2));
  });

  it("shows Ctrl+Enter when the caret is in a list, Tab at the seat", async () => {
    let instance: Editor | null = null;
    render(
      <GhostHarness
        body={"- eins\n- zwei\n\nNachsatz."}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    act(() => {
      editor.commands.setTextSelection(textPosition(editor, "zwei"));
    });
    const pill = screen.getByRole("button", { name: /Vorschlag übernehmen/ });
    await waitFor(() => expect(pill.textContent).toContain("Ctrl+Enter"));
    expect(pill.getAttribute("aria-keyshortcuts")).toBe("Control+Enter");
    act(() => {
      editor.commands.focus("end");
    });
    await waitFor(() => expect(pill.textContent).toContain("Tab"));
    expect(pill.getAttribute("aria-keyshortcuts")).toBe("Tab Control+Enter");
  });

  it("Ctrl+Enter in the prose accepts — the keyboard's other door", async () => {
    const onChange = vi.fn();
    render(<GhostHarness onChange={onChange} />);
    const box = await screen.findByRole("textbox");
    box.focus();
    fireEvent.keyDown(box, { key: "Enter", ctrlKey: true });
    expect(onChange).toHaveBeenLastCalledWith(`${BODY}\n\n${GHOST_TEXT}`);
    expect(screen.queryByTestId("ghost-preview")).toBeNull();
  });

  it("Tab outside the prose keeps its native meaning — focus moves, nothing inserts", async () => {
    const onChange = vi.fn();
    render(
      <>
        <GhostHarness onChange={onChange} />
        <button type="button">Anderswo</button>
      </>,
    );
    await screen.findByRole("textbox");
    const other = screen.getByRole("button", { name: "Anderswo" });
    other.focus();
    fireEvent.keyDown(other, { key: "Tab" });
    expect(onChange).not.toHaveBeenCalled();
    expect(screen.getByTestId("ghost-preview")).not.toBeNull();
  });

  it("an empty scene takes the proposal alone — no leading paragraph gap", async () => {
    const onChange = vi.fn();
    render(<GhostHarness body="" onChange={onChange} />);
    const box = await screen.findByRole("textbox");
    box.focus();
    fireEvent.keyDown(box, { key: "Tab" });
    expect(onChange).toHaveBeenLastCalledWith(GHOST_TEXT);
  });

  it("a multi-paragraph proposal keeps its own structure", async () => {
    const onChange = vi.fn();
    let instance: Editor | null = null;
    render(
      <GhostHarness
        text={"Erster Vorschlag.\n\nZweiter Vorschlag."}
        onChange={onChange}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const box = await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    act(() => {
      editor.commands.focus("end");
    });
    fireEvent.keyDown(box, { key: "Tab" });
    expect(onChange).toHaveBeenLastCalledWith(`${BODY}\n\nErster Vorschlag.\n\nZweiter Vorschlag.`);
  });

  it("a multi-paragraph proposal previews with the SAME breaks it inserts on Tab", async () => {
    const onChange = vi.fn();
    const proposal = "Erster Vorschlag.\n\nZweiter Vorschlag.\nMit harter Zeile.";
    let instance: Editor | null = null;
    render(
      <GhostHarness
        text={proposal}
        onChange={onChange}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const box = await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    // The preview draws the acceptance path's own structure (proseBlocks —
    // bodyToHtml's split): two paragraphs, the second with the hard break.
    const preview = screen.getByTestId("ghost-preview").querySelectorAll("p");
    expect(preview).toHaveLength(2);
    expect(preview[0]!.textContent).toBe("Erster Vorschlag.");
    expect(preview[1]!.querySelectorAll("br")).toHaveLength(1);
    expect(preview[1]!.textContent).toContain("Zweiter Vorschlag.");
    expect(preview[1]!.textContent).toContain("Mit harter Zeile.");
    // The pill rides inline after the LAST paragraph — the one-block geometry.
    const pill = screen.getByRole("button", { name: /Vorschlag übernehmen/ });
    expect(preview[1]!.contains(pill)).toBe(true);

    act(() => {
      editor.commands.focus("end");
    });
    fireEvent.keyDown(box, { key: "Tab" });
    expect(onChange).toHaveBeenLastCalledWith(
      `${BODY}\n\nErster Vorschlag.\n\nZweiter Vorschlag.\nMit harter Zeile.`,
    );
    // The inserted document carries the very breaks the preview drew: the
    // body's own paragraph plus the proposal's two, the hard break intact.
    const inserted = screen.getByRole("textbox").querySelectorAll("p");
    expect(inserted).toHaveLength(3);
    expect(inserted[1]!.textContent).toBe("Erster Vorschlag.");
    expect(inserted[2]!.querySelectorAll("br")).toHaveLength(1);
    expect(inserted[2]!.textContent).toBe("Zweiter Vorschlag.Mit harter Zeile.");
  });

  it("the preview trims and drops blank blocks exactly as the insertion does", async () => {
    const onChange = vi.fn();
    let instance: Editor | null = null;
    render(
      <GhostHarness
        text={"  Erster.\n\n \n\nZweiter.  "}
        onChange={onChange}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const box = await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    // The whitespace-only block is no paragraph — the shared split's rule.
    const preview = screen.getByTestId("ghost-preview").querySelectorAll("p");
    expect(preview).toHaveLength(2);
    expect(preview[0]!.textContent).toBe("Erster.");
    act(() => {
      editor.commands.focus("end");
    });
    fireEvent.keyDown(box, { key: "Tab" });
    expect(onChange).toHaveBeenLastCalledWith(`${BODY}\n\nErster.\n\nZweiter.`);
  });

  it("previews a pending list as real <ul>/<ol>, never literal markers", async () => {
    render(<GhostHarness text={"- eins\n- zwei\n\n3. drei\n4. vier"} />);
    await screen.findByRole("textbox");
    const preview = screen.getByTestId("ghost-preview");
    expect(preview.querySelectorAll("ul")).toHaveLength(1);
    expect(preview.querySelectorAll("ul > li")).toHaveLength(2);
    const ordered = preview.querySelector("ol");
    expect(ordered).not.toBeNull();
    expect(ordered?.getAttribute("start")).toBe("3");
    expect(preview.querySelectorAll("ol > li")).toHaveLength(2);
    expect(preview.textContent).not.toContain("- ");
  });

  it("keeps the [Tab] pill after a trailing list, outside it", async () => {
    render(<GhostHarness text={"- eins\n- zwei"} />);
    await screen.findByRole("textbox");
    const preview = screen.getByTestId("ghost-preview");
    const list = preview.querySelector("ul");
    const pill = screen.getByRole("button", { name: /Vorschlag übernehmen/ });
    expect(list).not.toBeNull();
    expect(list?.contains(pill)).toBe(false);
    expect(pill.parentElement?.contains(list)).toBe(true);
  });

  it("accepts after a trailing list as a top-level paragraph, not inside the last item", async () => {
    const onChange = vi.fn();
    let instance: Editor | null = null;
    render(
      <GhostHarness
        body={"- eins\n- zwei"}
        onChange={onChange}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const box = await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    act(() => {
      editor.commands.focus("end");
    });
    fireEvent.keyDown(box, { key: "Enter", ctrlKey: true });
    await waitFor(() =>
      expect(onChange).toHaveBeenLastCalledWith(`- eins\n- zwei\n\n${GHOST_TEXT}`),
    );
    const doc = editor.state.doc;
    expect(doc.childCount).toBe(2);
    expect(doc.child(0).type.name).toBe("bulletList");
    expect(doc.child(1).type.name).toBe("paragraph");
    expect(doc.child(0).textContent).not.toContain(GHOST_TEXT);
  });
});

describe("the ghost's voice — the hidden region speaks at each transition", () => {
  it("streaming → pending fills the hidden status; the preview itself wears no role", async () => {
    let land: (() => void) | undefined;
    render(
      <GhostHarness initialPhase="streaming" onPhase={(set) => { land = () => set("pending"); }} />,
    );
    await screen.findByRole("textbox");
    const live = screen.getByTestId("ghost-announcement");
    expect(live.getAttribute("role")).toBe("status");
    expect(live.className).toContain("sr-only");
    // Mounted empty: a live region announces changes, not initial content.
    expect(live.textContent).toBe("");
    act(() => {
      land?.();
    });
    expect(screen.getByTestId("ghost-preview")).not.toBeNull();
    expect(live.textContent).toBe(catalogText(de, "writing.workspace.ghost.ready"));
    // The visible proposal is no live region — the hidden one speaks.
    expect(screen.getByTestId("ghost-preview").querySelector('[role="status"]')).toBeNull();
  });

  it("idle → streaming fills the hidden status with the writing voice", async () => {
    let setPhase: ((phase: ContinuationPhase) => void) | undefined;
    render(
      <GhostHarness initialPhase="idle" onPhase={(set) => { setPhase = set; }} />,
    );
    await screen.findByRole("textbox");
    const live = screen.getByTestId("ghost-announcement");
    expect(live.textContent).toBe("");
    act(() => {
      setPhase?.("streaming");
    });
    expect(screen.getByTestId("ghost-preview")).not.toBeNull();
    // #900: the stream's start speaks through the hidden region; the
    // visible chip stays visual chrome (a mounted role=status is silent).
    expect(live.textContent).toBe(catalogText(de, "writing.workspace.ghost.writing"));
    expect(screen.getByTestId("ghost-preview").querySelector('[role="status"]')).toBeNull();
  });

  it("a pending face mounted without a stream stays silent — no transition, no words", async () => {
    render(<GhostHarness />);
    await screen.findByRole("textbox");
    expect(screen.getByTestId("ghost-announcement").textContent).toBe("");
  });

  it("a streaming or error face mounted without a transition stays silent", async () => {
    const { unmount } = render(<GhostHarness initialPhase="streaming" />);
    await screen.findByRole("textbox");
    expect(screen.getByTestId("ghost-announcement").textContent).toBe("");
    unmount();
    render(<GhostHarness initialPhase="error" />);
    await screen.findByRole("textbox");
    expect(screen.getByTestId("ghost-announcement").textContent).toBe("");
  });

  it("leaving pending clears the region — the next arrival speaks again", async () => {
    let setPhase: ((phase: ContinuationPhase) => void) | undefined;
    render(<GhostHarness initialPhase="streaming" onPhase={(set) => { setPhase = set; }} />);
    const box = await screen.findByRole("textbox");
    act(() => {
      setPhase?.("pending");
    });
    const live = screen.getByTestId("ghost-announcement");
    expect(live.textContent).toBe(catalogText(de, "writing.workspace.ghost.ready"));
    fireEvent.keyDown(box, { key: "Escape" });
    expect(live.textContent).toBe("");
    // The identical words, a second time: a change again, not a silence.
    act(() => {
      setPhase?.("streaming");
    });
    act(() => {
      setPhase?.("pending");
    });
    expect(live.textContent).toBe(catalogText(de, "writing.workspace.ghost.ready"));
  });
});

describe("Esc — the ghost owns it first", () => {
  it("dismisses the pending ghost", async () => {
    const onDismiss = vi.fn();
    render(<GhostHarness onDismiss={onDismiss} />);
    const box = await screen.findByRole("textbox");
    fireEvent.keyDown(box, { key: "Escape" });
    expect(onDismiss).toHaveBeenCalled();
    expect(screen.queryByTestId("ghost-preview")).toBeNull();
  });

  it("dismisses the streaming ghost too — a chosen stop, no error face", async () => {
    const onDismiss = vi.fn();
    render(<GhostHarness initialPhase="streaming" onDismiss={onDismiss} />);
    const box = await screen.findByRole("textbox");
    fireEvent.keyDown(box, { key: "Escape" });
    expect(onDismiss).toHaveBeenCalled();
    expect(screen.queryByTestId("ghost-preview")).toBeNull();
    expect(screen.queryByTestId("ghost-error")).toBeNull();
  });

  it("dismisses the error face too — Esc clears it", async () => {
    const onDismiss = vi.fn();
    render(<GhostHarness initialPhase="error" onDismiss={onDismiss} />);
    const box = await screen.findByRole("textbox");
    fireEvent.keyDown(box, { key: "Escape" });
    expect(onDismiss).toHaveBeenCalled();
    expect(screen.queryByTestId("ghost-error")).toBeNull();
  });

  it("yields to the leave guard: the guard answers first, the ghost waits (#1012)", async () => {
    const onDismiss = vi.fn();
    const onStay = vi.fn();
    const { rerender } = render(
      <GhostHarness guard overlayOpen onDismiss={onDismiss} onStay={onStay} />,
    );
    await screen.findByRole("textbox");
    const stay = screen.getByRole("button", { name: catalogText(de, "writing.workspace.guard.stay") });
    // The guard is the page's foreground overlay: Escape takes the safe
    // answer (stay) and the proposal keeps standing.
    fireEvent.keyDown(stay, { key: "Escape" });
    expect(onStay).toHaveBeenCalledTimes(1);
    expect(onDismiss).not.toHaveBeenCalled();
    expect(screen.getByTestId("ghost-preview")).not.toBeNull();
    // The guard closed; the next Esc is the ghost's own.
    rerender(<GhostHarness onDismiss={onDismiss} />);
    fireEvent.keyDown(screen.getByRole("textbox"), { key: "Escape" });
    expect(onDismiss).toHaveBeenCalled();
    expect(screen.queryByTestId("ghost-preview")).toBeNull();
  });

  it("no ghost, no interception — the guard's Esc works as before", async () => {
    const onStay = vi.fn();
    render(<GhostHarness initialPhase="idle" guard onStay={onStay} />);
    await screen.findByRole("textbox");
    const stay = screen.getByRole("button", { name: catalogText(de, "writing.workspace.guard.stay") });
    fireEvent.keyDown(stay, { key: "Escape" });
    expect(onStay).toHaveBeenCalledTimes(1);
  });

  it("stands down while a foreground overlay owns the keyboard (#1012)", async () => {
    const onDismiss = vi.fn();
    const { rerender } = render(<GhostHarness onDismiss={onDismiss} overlayOpen />);
    const box = await screen.findByRole("textbox");
    fireEvent.keyDown(box, { key: "Escape" });
    // The dialog/sheet owns Esc: the proposal waits for the next press.
    expect(onDismiss).not.toHaveBeenCalled();
    expect(screen.getByTestId("ghost-preview")).not.toBeNull();
    // The overlay closes; the ghost answers the next Esc.
    rerender(<GhostHarness onDismiss={onDismiss} overlayOpen={false} />);
    fireEvent.keyDown(box, { key: "Escape" });
    expect(onDismiss).toHaveBeenCalled();
    expect(screen.queryByTestId("ghost-preview")).toBeNull();
  });

  it("yields in the same commit the overlay opens — the listener reads the live flag (#1135)", async () => {
    const onDismiss = vi.fn();
    const add = vi.spyOn(document, "addEventListener");
    const remove = vi.spyOn(document, "removeEventListener");
    const { rerender } = render(<GhostHarness onDismiss={onDismiss} overlayOpen={false} />);
    await screen.findByRole("textbox");
    const captureAdds = () =>
      add.mock.calls.filter(([type, , capture]) => type === "keydown" && capture === true).length;
    const captureRemoves = () =>
      remove.mock.calls.filter(([type, , capture]) => type === "keydown" && capture === true).length;
    const addsBefore = captureAdds();
    // The pin is self-supporting: a render that never subscribed would pass
    // the "no new add" check for the wrong reason (#1135 review).
    expect(addsBefore).toBeGreaterThan(0);

    // The foreground flag flips. The ghost must not depend on a passive
    // re-subscription to see it: the listener subscribed while the overlay
    // was closed is the one that has to answer. Pre-fix the flag was a
    // dependency, so this rerender removed and re-added the listener — the
    // window in which a fast Escape reached the stale closure (#1135).
    rerender(<GhostHarness onDismiss={onDismiss} overlayOpen />);
    expect(captureAdds()).toBe(addsBefore);
    expect(captureRemoves()).toBe(0);

    // That same listener now reads the live flag: the proposal waits while
    // the foreground surface answers its own Escape.
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onDismiss).not.toHaveBeenCalled();
    expect(screen.getByTestId("ghost-preview")).not.toBeNull();

    add.mockRestore();
    remove.mockRestore();
  });
});

describe("the ghost's error face — KACHEL 8, the corrected copy", () => {
  it("names the wire's failure calmly — network and interrupted alike: the Grund chip, the title, the reassurance, the two doors", async () => {
    for (const code of ["network", "interrupted"]) {
      const { unmount } = render(<GhostHarness initialPhase="error" errorCode={code} />);
      await screen.findByRole("textbox");
      const face = screen.getByRole("alert");
      expect(face.textContent).toContain(catalogText(de, "writing.workspace.ghost.errorChip"));
      expect(face.textContent).toContain(catalogText(de, "writing.workspace.ghost.errorTitle"));
      expect(face.textContent).toContain(catalogText(de, "writing.workspace.ghost.errorBody"));
      // The body stays untouched — the reassurance is true.
      expect(screen.getByRole("textbox").textContent).toBe(BODY);
      expect(screen.getByRole("button", { name: catalogText(de, "writing.workspace.ghost.retry") })).not.toBeNull();
      expect(screen.getByRole("button", { name: catalogText(de, "writing.workspace.ghost.discard") })).not.toBeNull();
      unmount();
    }
  });

  it("a client-side crash names the app, never the lost connection", async () => {
    render(<GhostHarness initialPhase="error" errorCode="client-error" />);
    await screen.findByRole("textbox");
    const face = screen.getByRole("alert");
    expect(face.textContent).toContain(catalogText(de, "writing.workspace.ghost.errorClientChip"));
    expect(face.textContent).toContain(catalogText(de, "writing.workspace.ghost.errorClientTitle"));
    expect(face.textContent).toContain(catalogText(de, "writing.workspace.ghost.errorClientBody"));
    expect(face.textContent).not.toContain(catalogText(de, "writing.workspace.ghost.errorChip"));
    expect(face.textContent).not.toContain(catalogText(de, "writing.workspace.ghost.errorBody"));
  });

  it("a budget refusal names the window, never the lost connection", async () => {
    render(<GhostHarness initialPhase="error" errorCode="budget-refused" />);
    await screen.findByRole("textbox");
    const face = screen.getByRole("alert");
    expect(face.textContent).toContain(catalogText(de, "writing.workspace.ghost.errorBudgetChip"));
    expect(face.textContent).toContain(catalogText(de, "writing.workspace.ghost.errorBudgetBody"));
    expect(face.textContent).not.toContain(catalogText(de, "writing.workspace.ghost.errorChip"));
    expect(face.textContent).not.toContain(catalogText(de, "writing.workspace.ghost.errorBody"));
    // The reassurance is true here too: the scene's own words stand.
    expect(screen.getByRole("textbox").textContent).toBe(BODY);
  });

  it("an empty answer names the silence, never the lost connection", async () => {
    render(<GhostHarness initialPhase="error" errorCode="empty" />);
    await screen.findByRole("textbox");
    const face = screen.getByRole("alert");
    expect(face.textContent).toContain(catalogText(de, "writing.workspace.ghost.errorEmptyChip"));
    expect(face.textContent).toContain(catalogText(de, "writing.workspace.ghost.errorEmptyTitle"));
    expect(face.textContent).toContain(catalogText(de, "writing.workspace.ghost.errorEmptyBody"));
    expect(face.textContent).not.toContain(catalogText(de, "writing.workspace.ghost.errorChip"));
    expect(face.textContent).not.toContain(catalogText(de, "writing.workspace.ghost.errorBody"));
  });

  it("a refused ask names the refusal — the provider's and the 422's alike", async () => {
    for (const code of ["prompt-refused", "http-422"]) {
      const { unmount } = render(<GhostHarness initialPhase="error" errorCode={code} />);
      await screen.findByRole("textbox");
      const face = screen.getByRole("alert");
      expect(face.textContent).toContain(catalogText(de, "writing.workspace.ghost.errorRefusedChip"));
      expect(face.textContent).toContain(catalogText(de, "writing.workspace.ghost.errorRefusedTitle"));
      expect(face.textContent).toContain(catalogText(de, "writing.workspace.ghost.errorRefusedBody"));
      expect(face.textContent).not.toContain(catalogText(de, "writing.workspace.ghost.errorChip"));
      expect(face.textContent).not.toContain(catalogText(de, "writing.workspace.ghost.errorBody"));
      unmount();
    }
  });

  it("a configuration failure — no key, a refused key, an unknown model — points at the AI rules, never at the wire", async () => {
    for (const code of ["key-unavailable", "provider-auth", "model-not-found"]) {
      const { unmount } = render(<GhostHarness initialPhase="error" errorCode={code} />);
      await screen.findByRole("textbox");
      const face = screen.getByRole("alert");
      expect(face.textContent).toContain(catalogText(de, "writing.workspace.ghost.errorKeyChip"));
      expect(face.textContent).toContain(catalogText(de, "writing.workspace.ghost.errorKeyTitle"));
      expect(face.textContent).toContain(catalogText(de, "writing.workspace.ghost.errorKeyBody"));
      expect(face.textContent).not.toContain(catalogText(de, "writing.workspace.ghost.errorChip"));
      expect(face.textContent).not.toContain(catalogText(de, "writing.workspace.ghost.errorBody"));
      unmount();
    }
  });

  it("a continuation refused for a missing model shows the notice and the way to the AI rules", async () => {
    render(<GhostHarness initialPhase="error" errorCode="llm-not-configured" />);
    await screen.findByRole("textbox");
    const face = screen.getByRole("alert");
    expect(face.textContent).toContain(catalogText(de, "errors.llmNotConfigured"));
    const link = within(face).getByRole("link", { name: catalogText(de, "errors.aiSetup") });
    expect(link.getAttribute("href")).toBe("/settings/ai-regeln");
  });

  it("a continuation refused for the switched-off AI shows its own notice and the same way", async () => {
    // The user's own switch: the coded SSE error frame carries
    // `ai-disabled`, and the mapped sentence — not the fallback — speaks it.
    // The chip names the switch, not a missing setup: the partner may stand.
    render(<GhostHarness initialPhase="error" errorCode="ai-disabled" />);
    await screen.findByRole("textbox");
    const face = screen.getByRole("alert");
    expect(face.textContent).toContain(catalogText(de, "errors.aiDisabled"));
    expect(face.textContent).toContain(catalogText(de, "writing.workspace.ghost.errorOffChip"));
    expect(face.textContent).toContain(catalogText(de, "writing.workspace.ghost.errorKeyTitle"));
    expect(face.textContent).not.toContain(catalogText(de, "writing.workspace.ghost.errorKeyChip"));
    expect(face.textContent).not.toContain(catalogText(de, "writing.workspace.ghost.errorFallbackBody"));
    const link = within(face).getByRole("link", { name: catalogText(de, "errors.aiSetup") });
    expect(link.getAttribute("href")).toBe("/settings/ai-regeln");
  });

  it("an unlisted code falls back neutrally, never claiming a lost connection", async () => {
    // `http-500` is an app-side failure; `unknown` also covers malformed
    // answers, so neither may imply a broken connection or a broken config.
    for (const code of ["http-500", "unknown"]) {
      const { unmount } = render(<GhostHarness initialPhase="error" errorCode={code} />);
      await screen.findByRole("textbox");
      const face = screen.getByRole("alert");
      expect(face.textContent).toContain(catalogText(de, "writing.workspace.ghost.errorFallbackChip"));
      expect(face.textContent).toContain(catalogText(de, "writing.workspace.ghost.errorFallbackTitle"));
      expect(face.textContent).toContain(catalogText(de, "writing.workspace.ghost.errorFallbackBody"));
      expect(face.textContent).not.toContain(catalogText(de, "writing.workspace.ghost.errorChip"));
      expect(face.textContent).not.toContain(catalogText(de, "writing.workspace.ghost.errorBody"));
      expect(face.textContent).not.toContain(catalogText(de, "writing.workspace.ghost.errorKeyChip"));
      // The scene's own words stand untouched here too.
      expect(screen.getByRole("textbox").textContent).toBe(BODY);
      unmount();
    }
  });

  it("a gateway 502 is the wire's failure too — the dead API keeps its honest face", async () => {
    // The E2E stops the API behind Vite's proxy; the proxy answers 502, so
    // the dead-partner case must not fall to the neutral face.
    render(<GhostHarness initialPhase="error" errorCode="http-502" />);
    await screen.findByRole("textbox");
    const face = screen.getByRole("alert");
    expect(face.textContent).toContain(catalogText(de, "writing.workspace.ghost.errorChip"));
    expect(face.textContent).toContain(catalogText(de, "writing.workspace.ghost.errorTitle"));
    expect(face.textContent).toContain(catalogText(de, "writing.workspace.ghost.errorBody"));
    expect(face.textContent).not.toContain(catalogText(de, "writing.workspace.ghost.errorFallbackChip"));
    expect(face.textContent).not.toContain(catalogText(de, "writing.workspace.ghost.errorFallbackBody"));
  });

  it("Erneut versuchen re-runs the ask; Verwerfen clears the face", async () => {
    const onRetry = vi.fn();
    const onDismiss = vi.fn();
    const { unmount } = render(<GhostHarness initialPhase="error" onRetry={onRetry} onDismiss={onDismiss} />);
    await screen.findByRole("textbox");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.ghost.retry") }));
    expect(onRetry).toHaveBeenCalled();
    // The retry stands the streaming face up again.
    expect(screen.getByTestId("ghost-preview")).not.toBeNull();
    unmount();

    render(<GhostHarness initialPhase="error" onDismiss={onDismiss} />);
    await screen.findByRole("textbox");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.ghost.discard") }));
    expect(onDismiss).toHaveBeenCalled();
    expect(screen.queryByTestId("ghost-error")).toBeNull();
  });
});

describe("the autosave handoff — Tab inserts, the one write path saves", () => {
  function HandoffHarness({ onReady }: { onReady?: (editor: Editor | null) => void }) {
    const autosave = useAutosave("s1", "c1", "n1");
    const [phase, setPhase] = useState<ContinuationPhase>("pending");
    const continuation: Continuation = {
      phase,
      text: GHOST_TEXT,
      errorCode: null,
      start: () => setPhase("streaming"),
      dismiss: () => setPhase("idle"),
      retry: () => setPhase("streaming"),
    };
    return (
      <SceneEditor
        body={BODY}
        label="Szenenprosa"
        continuation={continuation}
        {...(onReady !== undefined ? { onReady } : {})}
        onChange={(body) => {
          continuation.dismiss();
          autosave.schedule(body);
        }}
      />
    );
  }

  it("the accepted body rides the debounce into the scene's PUT", async () => {
    api.PUT.mockImplementation(
      strictReply(
        reply.put("/api/writing/scenes/{scene_id}", 200, {
          id: "s1",
          chapter_id: "c1",
          title: "Szene",
          body: BODY,
          setting: null,
          story_time: null,
          position: 1,
          word_count: 1,
          body_version: "v-landed",
          created_at: "2026-11-01T10:00:00Z",
          updated_at: "2026-11-10T10:00:00Z",
        }),
        {
          params: { path: { scene_id: "s1" } },
          body: { body: `${BODY}\n\n${GHOST_TEXT}` },
        },
      ),
    );
    let instance: Editor | null = null;
    render(
      <HandoffHarness
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const box = await screen.findByRole("textbox");
    await waitFor(() => expect(box.textContent).toBe(BODY));
    const editor = await editorOf(() => instance);
    act(() => {
      editor.commands.focus("end");
    });
    // The debounce is the autosave's own clock — fake it from here on.
    vi.useFakeTimers();
    try {
      fireEvent.keyDown(box, { key: "Tab" });
      expect(api.PUT).not.toHaveBeenCalled();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(AUTOSAVE_DELAY_MS);
      });
      expect(api.PUT).toHaveBeenCalledWith("/api/writing/scenes/{scene_id}", {
        params: { path: { scene_id: "s1" } },
        body: { body: `${BODY}\n\n${GHOST_TEXT}` },
      });
      expect(api.PUT.mock.results[0]?.type).toBe("return");
      expect(
        ((await api.PUT.mock.results[0]!.value) as { response: Response }).response.status,
      ).toBe(200);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("the zen focus dimming (W4 Task 18) — the presets dim honestly", () => {
  const PARAGRAPHS = "Erster Absatz.\n\nZweiter Absatz.\n\nDritter Absatz.";

  async function mountWithFocus(focus: "paragraph" | "sentence" | "normal", body = PARAGRAPHS) {
    let instance: Editor | null = null;
    render(
      <SceneEditor
        body={body}
        label="Szenenprosa"
        focus={focus}
        onChange={() => {}}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const box = await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    // The DOM text carries no paragraph gaps or hard breaks — the body's
    // own characters in order (the plain text minus every newline).
    await waitFor(() => expect(box.textContent).toBe(body.split("\n").join("")));
    return { box, editor };
  }

  it("paragraph focus: the caret's paragraph stands, the others dim — and it follows the caret", async () => {
    const { box, editor } = await mountWithFocus("paragraph");
    // The default selection sits at the document start — the first paragraph.
    await waitFor(() => {
      const paragraphs = box.querySelectorAll("p");
      expect(paragraphs[0]!.className).toContain("zen-active-block");
      expect(paragraphs[1]!.className).toContain("zen-dim-block");
      expect(paragraphs[2]!.className).toContain("zen-dim-block");
    });
    // Move the caret into the second paragraph — the dimming follows.
    act(() => {
      const insideSecond = editor.state.doc.child(0).nodeSize + 2;
      editor.commands.setTextSelection(insideSecond);
    });
    await waitFor(() => {
      const paragraphs = box.querySelectorAll("p");
      expect(paragraphs[0]!.className).toContain("zen-dim-block");
      expect(paragraphs[1]!.className).toContain("zen-active-block");
      expect(paragraphs[2]!.className).toContain("zen-dim-block");
    });
  });

  it("sentence focus: only the caret's sentence stands, across paragraph borders", async () => {
    const { box, editor } = await mountWithFocus("sentence", "Eins zwei. Drei vier.\n\nFünf sechs.");
    // Caret into the first paragraph's second sentence.
    act(() => {
      editor.commands.setTextSelection(12); // "Eins zwei. D|" — inside "Drei vier."
    });
    await waitFor(() => {
      const first = box.querySelectorAll("p")[0];
      expect(first).toBeDefined();
      const dimmed = first!.querySelectorAll(".zen-dim-inline");
      expect(dimmed.length).toBeGreaterThan(0);
      expect(dimmed[0]!.textContent).toBe("Eins zwei. ");
    });
    const second = box.querySelectorAll("p")[1];
    expect(second).toBeDefined();
    expect(second!.querySelector(".zen-dim-inline")?.textContent).toBe("Fünf sechs.");
    expect(box.querySelector(".zen-active-block")).toBeNull();
  });

  it("sentence focus reads across a hard break — the positions stay the document's own", async () => {
    const { box, editor } = await mountWithFocus("sentence", "Eins\nzwei. Drei vier.");
    act(() => {
      editor.commands.setTextSelection(13); // inside "Drei vier."
    });
    await waitFor(() => {
      const dimmed = box.querySelectorAll(".zen-dim-inline");
      expect(dimmed.length).toBeGreaterThan(0);
      expect(dimmed[0]!.textContent).toBe("Eins");
    });
    // The hard break itself is not text — the second line's fragment dims
    // as its own span, never swallowing the break.
    const dimmedTexts = [...box.querySelectorAll(".zen-dim-inline")].map((node) => node.textContent);
    expect(dimmedTexts).toContain("zwei. ");
    expect(box.textContent).toBe("Einszwei. Drei vier.");
  });

  it("normal focus dims nothing — and a mode change leaves the document untouched", async () => {
    const { box, editor } = await mountWithFocus("normal");
    expect(box.querySelector(".zen-dim-block")).toBeNull();
    expect(box.querySelector(".zen-dim-inline")).toBeNull();
    expect(box.querySelector(".zen-active-block")).toBeNull();
    expect(editor.getText()).toBe(PARAGRAPHS);
  });

  it("typing keeps the dimming live — the document change recomputes it", async () => {
    const { box, editor } = await mountWithFocus("paragraph");
    act(() => {
      editor.commands.insertContentAt(editor.state.doc.content.size, "<p>Vierter Absatz.</p>");
    });
    await waitFor(() => {
      const paragraphs = box.querySelectorAll("p");
      expect(paragraphs).toHaveLength(4);
      // The insertion leaves the caret in the new paragraph — it stands.
      expect(paragraphs[3]!.className).toContain("zen-active-block");
      expect(paragraphs[0]!.className).toContain("zen-dim-block");
    });
  });
});

describe("paste and drop go through the scene profile", () => {
  // jsdom lays out nothing and has no elementFromPoint; ProseMirror's drop
  // handler asks it for the drop target before the handleDrop prop runs.
  beforeAll(() => {
    Object.defineProperty(document, "elementFromPoint", {
      configurable: true,
      value: () => document.querySelector(".workspace-prose-live .ProseMirror") ?? document.body,
    });
  });
  afterAll(() => {
    Reflect.deleteProperty(document, "elementFromPoint");
  });

  function clipboard(text: string, html = "", files: unknown[] = []) {
    return { getData: (type: string) => (type === "text/plain" ? text : type === "text/html" ? html : ""), files };
  }

  it("normalizes a pasted document and reports every changed construct", async () => {
    const onChange = vi.fn();
    render(<SceneEditor body="Start." onChange={onChange} label="Prosa" />);
    const box = await screen.findByRole("textbox");
    fireEvent.paste(box, {
      clipboardData: clipboard(
        "# Kapitel\n\n- eins\n- zwei\n\n`code`\n\n[Site](https://example.com)",
      ),
    });

    const report = await screen.findByTestId("paste-report");
    const reportText = report.textContent ?? "";
    expect(reportText).toContain(catalogText(de, "writing.workspace.editor.pasteReportTitle"));
    expect(screen.getByTestId("paste-announcement").textContent).toContain(
      catalogText(de, "writing.workspace.editor.pasteReportTitle"),
    );
    for (const key of ["heading", "code", "link"] as const) {
      expect(reportText).toContain(catalogText(de, `writing.workspace.editor.pasteConstruct.${key}`));
    }
    await waitFor(() => expect(box.textContent).toContain("Kapitel"));
    expect(box.textContent).not.toContain("#");
    expect(onChange).toHaveBeenLastCalledWith(expect.stringContaining("Kapitel"));

    fireEvent.click(
      screen.getByRole("button", { name: catalogText(de, "writing.workspace.editor.pasteReportDismiss") }),
    );
    expect(screen.queryByTestId("paste-report")).toBeNull();
  });

  it("turns pasted Markdown into real marks without a report", async () => {
    render(<SceneEditor body="" onChange={() => {}} label="Prosa" />);
    const box = await screen.findByRole("textbox");
    fireEvent.paste(box, { clipboardData: clipboard("**fett** und *weich*") });

    await waitFor(() => expect(box.querySelector("strong")?.textContent).toBe("fett"));
    expect(box.querySelector("em")?.textContent).toBe("weich");
    expect(screen.queryByTestId("paste-report")).toBeNull();
  });

  it("turns a plain-text list paste into a real list without a report", async () => {
    render(<SceneEditor body="" onChange={() => {}} label="Prosa" />);
    const box = await screen.findByRole("textbox");
    fireEvent.paste(box, { clipboardData: clipboard("- eins\n- zwei") });

    await waitFor(() => expect(box.querySelectorAll("ul > li")).toHaveLength(2));
    expect(box.querySelector("ul")?.textContent).toBe("einszwei");
    expect(screen.queryByTestId("paste-report")).toBeNull();
  });

  it("keeps ProseMirror's slice for a rich HTML list with supported marks", async () => {
    render(<SceneEditor body="" onChange={() => {}} label="Prosa" />);
    const box = await screen.findByRole("textbox");
    fireEvent.paste(box, {
      clipboardData: clipboard(
        "eins zwei",
        "<ul><li><strong>eins</strong></li><li>zwei</li></ul>",
      ),
    });

    await waitFor(() => expect(box.querySelectorAll("ul > li")).toHaveLength(2));
    expect(box.querySelector("ul")?.querySelector("strong")?.textContent).toBe("eins");
    expect(screen.queryByTestId("paste-report")).toBeNull();
  });

  it("clears the report when a supported rich paste follows", async () => {
    render(<SceneEditor body="" onChange={() => {}} label="Prosa" />);
    const box = await screen.findByRole("textbox");
    fireEvent.paste(box, { clipboardData: clipboard("# Kapitel") });
    await screen.findByTestId("paste-report");
    fireEvent.paste(box, {
      clipboardData: clipboard("fett", "<p><strong>fett</strong></p>"),
    });
    await waitFor(() => expect(screen.queryByTestId("paste-report")).toBeNull());
  });

  it("does not replace a selection with pasted whitespace", async () => {
    const onChange = vi.fn();
    render(<SceneEditor body="Bleibt." onChange={onChange} label="Prosa" />);
    const box = await screen.findByRole("textbox");
    fireEvent.paste(box, { clipboardData: clipboard("   ") });
    expect(box.textContent).toBe("Bleibt.");
    expect(onChange).not.toHaveBeenCalled();
  });

  it("reports a pasted image and inserts nothing", async () => {
    render(<SceneEditor body="Start." onChange={() => {}} label="Prosa" />);
    const box = await screen.findByRole("textbox");
    fireEvent.paste(box, {
      clipboardData: clipboard("", '<img src="x.png">', [{ type: "image/png" }]),
    });

    const report = await screen.findByTestId("paste-report");
    expect(report.textContent).toContain(
      catalogText(de, "writing.workspace.editor.pasteConstruct.image"),
    );
    expect(box.textContent).toBe("Start.");
  });

  it("names a dropped non-image file as a file", async () => {
    render(<SceneEditor body="Start." onChange={() => {}} label="Prosa" />);
    const box = await screen.findByRole("textbox");
    fireEvent.paste(box, {
      clipboardData: clipboard("", "", [{ type: "text/markdown" }]),
    });
    const report = await screen.findByTestId("paste-report");
    expect(report.textContent).toContain(
      catalogText(de, "writing.workspace.editor.pasteConstruct.file"),
    );
  });

  it("normalizes a dropped document the same way", async () => {
    const onChange = vi.fn();
    render(<SceneEditor body="Start." onChange={onChange} label="Prosa" />);
    const box = await screen.findByRole("textbox");
    fireEvent.drop(box, { dataTransfer: clipboard("# Kapitel\n\nText.") });

    const report = await screen.findByTestId("paste-report");
    expect(report.textContent).toContain(
      catalogText(de, "writing.workspace.editor.pasteConstruct.heading"),
    );
    await waitFor(() => expect(box.textContent).toContain("Kapitel"));
    expect(box.textContent).not.toContain("#");
  });
});

describe("typing converts — Q1", () => {
  /** The editor at the empty paragraph's start, the writer's seat focused. */
  async function mountTyping(onChange = vi.fn()) {
    let instance: Editor | null = null;
    const utils = render(
      <SceneEditor
        body=""
        onChange={onChange}
        label="Prosa"
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const editor = await editorOf(() => instance);
    const box = screen.getByRole("textbox", { name: "Prosa" });
    box.focus();
    return { editor, box, onChange, ...utils };
  }

  it("a typed *pair* converts at the space — italic at a paragraph start", async () => {
    const { editor, onChange } = await mountTyping();
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    await user.keyboard("*wort* ");
    await waitFor(() => expect(onChange).toHaveBeenCalled());
    const emitted = sceneTextFromDoc(editor.getJSON());
    expect(emitted).toBe("*wort*");
    // The mark is real: the paragraph carries an italic text node, not stars.
    expect(editor.state.doc.textContent).not.toContain("*");
  });

  it("a typed **pair** converts at the space — bold at a paragraph start", async () => {
    const { editor, onChange } = await mountTyping();
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    await user.keyboard("**wort** ");
    await waitFor(() => expect(onChange).toHaveBeenCalled());
    expect(sceneTextFromDoc(editor.getJSON())).toBe("**wort**");
    expect(editor.state.doc.textContent).not.toContain("*");
  });

  it("(*x*) stays literal — stored escaped, and a reload shows the characters", async () => {
    const { editor, onChange } = await mountTyping();
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    await user.keyboard("(*x*)");
    await waitFor(() => expect(onChange).toHaveBeenCalled());
    // The rule never fired: the stars are letters, and the serializer escapes
    // them so the row cannot become syntax on read-back.
    expect(editor.state.doc.textContent).toBe("(*x*)");
    expect(onChange).toHaveBeenLastCalledWith("(\\*x\\*)");

    // The reload side of the same promise: the escaped row parses back to
    // the literal characters the writer typed.
    render(<SceneEditor body={"(\\*x\\*)"} onChange={() => {}} label="Prosa" />);
    const reloaded = await screen.findAllByRole("textbox", { name: "Prosa" });
    expect(reloaded[reloaded.length - 1]!.textContent).toBe("(*x*)");
  });

  it("un*glaublich* stays literal — a star glued to word characters pairs with nothing", async () => {
    const { editor, onChange } = await mountTyping();
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    await user.keyboard("un*glaublich*");
    await waitFor(() => expect(onChange).toHaveBeenCalled());
    expect(editor.state.doc.textContent).toBe("un*glaublich*");
    expect(onChange).toHaveBeenLastCalledWith("un\\*glaublich\\*");
  });

  it("undo restores the typed stars — the conversion is its own history event", async () => {
    const { editor, onChange } = await mountTyping();
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    await user.keyboard("*wort* ");
    await waitFor(() => expect(onChange).toHaveBeenCalled());
    expect(editor.state.doc.textContent).not.toContain("*");

    // The stock history holds one event per step: the trailing space, the
    // conversion, the typing. Undo walks them back one at a time, never a
    // jump to empty.
    const italicTextNodes = () => {
      let count = 0;
      editor.state.doc.descendants((node) => {
        if (node.isText && node.marks.some((mark) => mark.type.name === "italic")) count += 1;
        return true;
      });
      return count;
    };

    // The space's event lifts first: the converted state minus the space —
    // the mark still stands, so the conversion was separable from typing.
    expect(editor.commands.undo()).toBe(true);
    expect(editor.state.doc.textContent).toBe("wort");
    expect(italicTextNodes()).toBe(1);

    // The conversion's own event: the typed stars are literal text again,
    // the mark gone.
    expect(editor.commands.undo()).toBe(true);
    expect(editor.state.doc.textContent).toBe("*wort*");
    expect(italicTextNodes()).toBe(0);
  });

  it("a whole-run both-marks span emits the underscore-safe wrap __*…*__", async () => {
    const { editor, onChange } = await mountTyping();
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    await user.keyboard("Wort zwei");
    await waitFor(() => expect(onChange).toHaveBeenCalled());
    act(() => {
      editor.commands.selectAll();
    });
    await user.keyboard("{Control>}i{/Control}");
    await user.keyboard("{Control>}b{/Control}");
    await waitFor(() =>
      expect(onChange).toHaveBeenLastCalledWith("__*Wort zwei*__"),
    );
    // The parse-side canonical of the glued form is the em-outer wrap; the
    // select-all emission is the serializer's own strong-outer choice.
    expect(canonicalize("***beide***", SCENE_PROFILE_ID).text).toBe("_**beide**_");
  });

  it("a span glued to word characters emits ***…*** — the canonical fixed point", async () => {
    const { editor, onChange } = await mountTyping();
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    await user.keyboard("abcdef");
    await waitFor(() => expect(onChange).toHaveBeenCalled());
    // Select the run bcd: marked, and glued to word characters on both sides.
    act(() => {
      editor.commands.setTextSelection({ from: 2, to: 5 });
    });
    await user.keyboard("{Control>}i{/Control}");
    await user.keyboard("{Control>}b{/Control}");
    await waitFor(() => expect(onChange).toHaveBeenLastCalledWith("a***bcd***ef"));
    // The emission round-trips: the glued form is a fixed point of the read.
    expect(canonicalize("a***bcd***ef", SCENE_PROFILE_ID).text).toBe("a***bcd***ef");
  });
});

describe("the confirmed split — the draft at the caret, the panel, the shortcut", () => {
  async function mount(body: string, props: Partial<Parameters<typeof SceneEditor>[0]> = {}) {
    let instance: Editor | null = null;
    const utils = render(
      <SceneEditor
        body={body}
        onChange={() => {}}
        label="Prosa"
        onReady={(editor) => {
          instance = editor;
        }}
        {...props}
      />,
    );
    const editor = await editorOf(() => instance);
    return { ...utils, editor };
  }

  function select(editor: Editor, text: string) {
    act(() => {
      editor.commands.setTextSelection(textPosition(editor, text));
    });
  }

  function paste(text: string) {
    return {
      getData: (type: string) => (type === "text/plain" ? text : ""),
      files: [],
    };
  }

  it("a paragraph becomes the title; the slices exclude exactly that paragraph", async () => {
    const { editor } = await mount("Erster Absatz.\n\nTitel der Szene.\n\nDritter Absatz.");
    select(editor, "Titel der Szene");
    expect(splitDraftFromEditor(editor, "shortcut")).toEqual({
      source: "shortcut",
      defaultTitle: "Titel der Szene.",
      restoreBody: "Titel der Szene.",
      before: "Erster Absatz.",
      after: "Dritter Absatz.",
      marker: false,
    });
  });

  it("the `## ` marker is always removed and never becomes the title", async () => {
    const { editor } = await mount("Vorher.\n\n\\##\n\nNachher.");
    select(editor, "##");
    expect(splitDraftFromEditor(editor, "accelerator")).toEqual({
      source: "accelerator",
      defaultTitle: "",
      restoreBody: "",
      before: "Vorher.",
      after: "Nachher.",
      marker: true,
    });
  });

  it("a list block splits before the list, with an empty default title", async () => {
    const { editor } = await mount("- eins\n- zwei\n\nDanach.");
    select(editor, "zwei");
    expect(splitDraftFromEditor(editor, "shortcut")).toEqual({
      source: "shortcut",
      defaultTitle: "",
      restoreBody: "",
      before: "",
      after: "- eins\n- zwei\n\nDanach.",
      marker: false,
    });
  });

  it("isSplitAcceleratorInput sees only the space after `##` in an empty top-level paragraph", async () => {
    const { editor } = await mount("\\##");
    const end = editor.state.doc.resolve(textPosition(editor, "##")).end();
    expect(isSplitAcceleratorInput(editor.state, end, end, " ")).toBe(true);
    // A space anywhere else, or another character, is no command.
    expect(isSplitAcceleratorInput(editor.state, end - 1, end - 1, " ")).toBe(false);
    expect(isSplitAcceleratorInput(editor.state, end, end, "x")).toBe(false);

    const { editor: prose } = await mount("Text.");
    const proseInside = textPosition(prose, "Text.");
    expect(isSplitAcceleratorInput(prose.state, proseInside, proseInside, " ")).toBe(false);

    const { editor: list } = await mount("- \\##\n- zwei");
    const listInside = textPosition(list, "##");
    expect(isSplitAcceleratorInput(list.state, listInside, listInside, " ")).toBe(false);
  });

  it("a splitRequest token opens the labelled panel, focuses the title and cancels clean", async () => {
    const onChange = vi.fn();
    const onSplit = vi.fn(async () => null);
    let instance: Editor | null = null;
    render(
      <SceneEditor
        body="Erster Absatz.\n\nZweiter Absatz."
        onChange={onChange}
        label="Prosa"
        onSplit={onSplit}
        splitRequest={{ token: 1, sceneId: "s1" }}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const panel = await screen.findByRole("dialog", {
      name: catalogText(de, "writing.workspace.split.title"),
    });
    expect(within(panel).getByTestId("scene-split-preview").textContent).toBe(
      catalogText(de, "writing.workspace.split.previewMenu").replace(
        "{title}",
        catalogText(de, "writing.workspace.split.titlePlaceholder"),
      ),
    );
    expect(within(panel).getByText(catalogText(de, "writing.workspace.split.body"))).toBeTruthy();
    expect(document.activeElement).toBe(
      within(panel).getByLabelText(catalogText(de, "writing.workspace.split.titleLabel")),
    );
    // The open panel is the second lock on the same editability seam: the
    // prose behind the preview cannot be edited, so assistive tech must
    // hear the read-only state there too.
    const editor = await editorOf(() => instance);
    const proseBox = screen.getByRole("textbox", { name: "Prosa" });
    expect(proseBox.getAttribute("aria-readonly")).toBe("true");
    // The close lifts the lock on the live instance before the re-render's
    // effect can run: when the unlock reaches setEditable, the accessible
    // read-only state must already agree, or a focus landing in that window
    // is misannounced as read-only.
    const readonlyAtUnlock: (string | null)[] = [];
    const setEditable = editor.setEditable.bind(editor);
    vi.spyOn(editor, "setEditable").mockImplementation((...args) => {
      readonlyAtUnlock.push(proseBox.getAttribute("aria-readonly"));
      setEditable(...args);
    });
    fireEvent.click(within(panel).getByRole("button", { name: catalogText(de, "writing.workspace.split.cancel") }));
    expect(screen.queryByTestId("scene-split-panel")).toBeNull();
    expect(readonlyAtUnlock).toEqual([null]);
    expect(proseBox.getAttribute("aria-readonly")).toBe(null);
    expect(onSplit).not.toHaveBeenCalled();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("Mod-Shift-Enter opens the panel; confirm sends the canonical request and closes on null", async () => {
    const onSplit = vi.fn(async () => null);
    const { editor } = await mount("Erster Absatz.\n\nTitel der Szene.\n\nDritter Absatz.", { onSplit });
    select(editor, "Titel der Szene");
    fireEvent.keyDown(screen.getByRole("textbox"), {
      key: "Enter",
      ctrlKey: true,
      shiftKey: true,
    });
    const panel = await screen.findByTestId("scene-split-panel");
    fireEvent.click(within(panel).getByRole("button", { name: catalogText(de, "writing.workspace.split.confirm") }));
    await waitFor(() => expect(onSplit).toHaveBeenCalledTimes(1));
    expect(onSplit).toHaveBeenCalledWith({
      title: "Titel der Szene.",
      before: "Erster Absatz.",
      after: "Dritter Absatz.",
      originalBody: "Erster Absatz.\n\nTitel der Szene.\n\nDritter Absatz.",
    });
    await waitFor(() => expect(screen.queryByTestId("scene-split-panel")).toBeNull());
    // The confirmed close lifts the lock through the same seam: the editable
    // prose carries no aria-readonly once the panel is gone.
    expect(screen.getByRole("textbox", { name: "Prosa" }).getAttribute("aria-readonly")).toBe(null);
  });

  it("a replaced title keeps the paragraph under the typed title — no text is lost", async () => {
    const onSplit = vi.fn(async () => null);
    const { editor } = await mount("Erster Absatz.\n\nTitel der Szene.\n\nDritter Absatz.", { onSplit });
    select(editor, "Titel der Szene");
    fireEvent.keyDown(screen.getByRole("textbox"), {
      key: "Enter",
      ctrlKey: true,
      shiftKey: true,
    });
    const input = await screen.findByLabelText(catalogText(de, "writing.workspace.split.titleLabel"));
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    await user.clear(input);
    await user.type(input, "Nacht");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.split.confirm") }));
    await waitFor(() => expect(onSplit).toHaveBeenCalledTimes(1));
    expect(onSplit).toHaveBeenCalledWith({
      title: "Nacht",
      before: "Erster Absatz.",
      after: "Titel der Szene.\n\nDritter Absatz.",
      originalBody: "Erster Absatz.\n\nTitel der Szene.\n\nDritter Absatz.",
    });
  });

  it("an empty title keeps the paragraph in the new scene — no text is lost", async () => {
    const onSplit = vi.fn(async () => null);
    const { editor } = await mount("Erster Absatz.\n\nTitel der Szene.\n\nDritter Absatz.", { onSplit });
    select(editor, "Titel der Szene");
    fireEvent.keyDown(screen.getByRole("textbox"), {
      key: "Enter",
      ctrlKey: true,
      shiftKey: true,
    });
    const input = await screen.findByLabelText(catalogText(de, "writing.workspace.split.titleLabel"));
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    await user.clear(input);
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.split.confirm") }));
    await waitFor(() => expect(onSplit).toHaveBeenCalledTimes(1));
    expect(onSplit).toHaveBeenCalledWith(
      expect.objectContaining({
        title: "",
        before: "Erster Absatz.",
        after: "Titel der Szene.\n\nDritter Absatz.",
      }),
    );
  });

  it("the preview names the title and follows the input", async () => {
    const { editor } = await mount("Erster Absatz.\n\nTitel der Szene.\n\nDritter Absatz.", {
      onSplit: async () => null,
    });
    select(editor, "Titel der Szene");
    fireEvent.keyDown(screen.getByRole("textbox"), {
      key: "Enter",
      ctrlKey: true,
      shiftKey: true,
    });
    const preview = await screen.findByTestId("scene-split-preview");
    expect(preview.textContent).toBe(
      catalogText(de, "writing.workspace.split.preview").replace("{title}", "Titel der Szene."),
    );
    const input = screen.getByLabelText(catalogText(de, "writing.workspace.split.titleLabel"));
    fireEvent.change(input, { target: { value: "Neu" } });
    // A title of the writer's own leaves the paragraph in the body; the
    // preview promises that, not a title that would swallow the text.
    expect(preview.textContent).toBe(
      catalogText(de, "writing.workspace.split.previewCustomTitle").replace("{title}", "Neu"),
    );
    fireEvent.change(input, { target: { value: "" } });
    // A cleared title restores the paragraph as prose — the preview says so
    // instead of promising a title the new scene will not have.
    expect(preview.textContent).toBe(catalogText(de, "writing.workspace.split.previewEmptyTitle"));
  });

  it("Escape cancels and returns focus to the prose", async () => {
    const { editor } = await mount("Erster Absatz.\n\nZweiter Absatz.", {
      onSplit: async () => null,
    });
    select(editor, "Zweiter Absatz.");
    fireEvent.keyDown(screen.getByRole("textbox"), {
      key: "Enter",
      ctrlKey: true,
      shiftKey: true,
    });
    const input = await screen.findByLabelText(catalogText(de, "writing.workspace.split.titleLabel"));
    expect(document.activeElement).toBe(input);
    fireEvent.keyDown(input, { key: "Escape" });
    await waitFor(() => expect(screen.queryByTestId("scene-split-panel")).toBeNull());
    // The panel's lock lifted on the live instance before the focus return:
    // the prose is editable again, not a locked editor with a stolen caret.
    expect(editor.isEditable).toBe(true);
    await waitFor(() =>
      expect(document.activeElement).toBe(
        screen.getByRole("textbox", { name: "Prosa" }),
      ),
    );
  });

  it("the split panel's lock shows the read-only note — the chrome stands down, the pill waits", async () => {
    const continuation: Continuation = {
      phase: "pending",
      text: "Der Vorschlag steht.",
      errorCode: null,
      start: () => {},
      dismiss: () => {},
      retry: () => {},
    };
    const { editor } = await mount("Erster Absatz.\n\nZweiter Absatz.", {
      onSplit: async () => null,
      continuation,
    });
    select(editor, "Zweiter Absatz.");
    fireEvent.keyDown(screen.getByRole("textbox"), {
      key: "Enter",
      ctrlKey: true,
      shiftKey: true,
    });
    await screen.findByTestId("scene-split-panel");
    expect(editor.isEditable).toBe(false);
    // The lock draws the note instead of the formatting chrome — the
    // floating bar and the static row alike, even with a standing selection.
    expect(screen.queryByRole("toolbar")).toBeNull();
    expect(screen.queryByRole("group", { name: catalogText(de, "writing.workspace.editor.blockFormatting") })).toBeNull();
    expect(screen.getByTestId("editor-read-only-note").textContent).toBe(
      catalogText(de, "writing.workspace.editor.readOnly"),
    );
    // The ghost's acceptance would die with the same lock: its pill is a
    // disabled affordance while the panel stands, not a button that looks live.
    const pill = screen.getByRole("button", { name: /Vorschlag übernehmen/ }) as HTMLButtonElement;
    expect(pill.disabled).toBe(true);
  });

  it("Escape does nothing while the confirm is on the wire", async () => {
    let resolve!: (value: MessageKey | null) => void;
    const onSplit = vi.fn(
      () => new Promise<MessageKey | null>((done) => {
        resolve = done;
      }),
    );
    const { editor } = await mount("Erster Absatz.\n\nZweiter Absatz.", { onSplit });
    select(editor, "Zweiter Absatz.");
    fireEvent.keyDown(screen.getByRole("textbox"), {
      key: "Enter",
      ctrlKey: true,
      shiftKey: true,
    });
    fireEvent.click(
      await screen.findByRole("button", { name: catalogText(de, "writing.workspace.split.confirm") }),
    );
    await waitFor(() => expect(onSplit).toHaveBeenCalledTimes(1));
    const panel = screen.getByTestId("scene-split-panel");
    const busy = within(panel).getByRole("button", {
      name: catalogText(de, "writing.workspace.split.busy"),
    });
    expect((busy as HTMLButtonElement).disabled).toBe(true);

    fireEvent.keyDown(panel, { key: "Escape" });
    expect(screen.getByTestId("scene-split-panel")).toBeTruthy();
    expect(onSplit).toHaveBeenCalledTimes(1);

    resolve(null);
    await waitFor(() => expect(screen.queryByTestId("scene-split-panel")).toBeNull());
  });

  it("an error key keeps the panel open and shows the localized message", async () => {
    const onSplit = vi.fn(async () => "writing.workspace.split.failed" as const);
    const { editor } = await mount("Erster Absatz.\n\nZweiter Absatz.", { onSplit });
    select(editor, "Zweiter Absatz.");
    fireEvent.keyDown(screen.getByRole("textbox"), {
      key: "Enter",
      ctrlKey: true,
      shiftKey: true,
    });
    fireEvent.click(
      await screen.findByRole("button", { name: catalogText(de, "writing.workspace.split.confirm") }),
    );
    const error = await screen.findByTestId("scene-split-error");
    expect(error.textContent).toBe(catalogText(de, "writing.workspace.split.failed"));
    expect(screen.getByTestId("scene-split-panel")).toBeTruthy();
  });

  it("the shortcut stands down while a foreground overlay owns the keyboard", async () => {
    const { editor } = await mount("Erster Absatz.", { onSplit: async () => null, overlayOpen: true });
    select(editor, "Erster Absatz.");
    fireEvent.keyDown(screen.getByRole("textbox"), {
      key: "Enter",
      ctrlKey: true,
      shiftKey: true,
    });
    expect(screen.queryByTestId("scene-split-panel")).toBeNull();
  });

  it("the accelerator opens on the typed space after `##` — and claims nothing", async () => {
    const { editor } = await mount("\\##", { onSplit: async () => null });
    const end = editor.state.doc.resolve(textPosition(editor, "##")).end();
    const handler = editor.view.props.handleTextInput;
    expect(typeof handler).toBe("function");
    let outcome: unknown = "unset";
    act(() => {
      outcome = handler?.(editor.view, end, end, " ", () => editor.state.tr);
    });
    // Not handled: ProseMirror inserts the space, the panel opens.
    expect(outcome).toBeUndefined();
    expect(await screen.findByTestId("scene-split-panel")).toBeTruthy();
  });

  it("the accelerator stands down while a foreground overlay owns the keyboard", async () => {
    const { editor } = await mount("\\##", {
      onSplit: async () => null,
      overlayOpen: true,
    });
    const end = editor.state.doc.resolve(textPosition(editor, "##")).end();
    const handler = editor.view.props.handleTextInput;
    expect(typeof handler).toBe("function");
    let outcome: unknown = "unset";
    act(() => {
      outcome = handler?.(editor.view, end, end, " ", () => editor.state.tr);
    });
    expect(outcome).toBeUndefined();
    expect(screen.queryByTestId("scene-split-panel")).toBeNull();
  });

  it("a pasted `## ` line never opens the command — the accelerator is typing only", async () => {
    render(<SceneEditor body="Start." onChange={() => {}} label="Prosa" onSplit={async () => null} />);
    const box = await screen.findByRole("textbox");
    fireEvent.paste(box, { clipboardData: paste("## Titel") });
    await waitFor(() => expect(box.textContent).toContain("Titel"));
    expect(screen.queryByTestId("scene-split-panel")).toBeNull();
  });
});

/** The prose sink (stage 2, Task 2 — spec 8.3/8.5.1-2/8.6 reject half):
 *  the doc-untouched widget preview, the React bar beneath the ghost,
 *  exact rejection by Esc and by button, the typing auto-clear, the
 *  locked accept face, the floating bar's stand-down, and the desktop-only
 *  focus-on-create guard. Acceptance behind the same bar (button splice
 *  below; the full matrix and handling in the describes after this one). */
const SINK_BODY = "Der Nebel kam von See.";
const SINK_TEXT = "Die Sonne hob sich über den See.";

function sinkProposal(
  from: number,
  to: number,
  kind: "insert" | "replace",
  text = SINK_TEXT,
  direction?: { anchor: number; head: number },
): SinkProposal {
  return {
    sceneId: "scene-1",
    epoch: "1",
    novelId: "novel-1",
    from,
    to,
    anchor: direction?.anchor ?? from,
    head: direction?.head ?? to,
    kind,
    text,
  };
}

/** The sink as a stateful stand-in (GhostHarness's shape): dismiss rests
 *  the proposal at null exactly as the page hook does, so the keyboard and
 *  button legs see the real precedence. onStand hands the test the setter
 *  — the null→standing transition drives the focus choreography. */
function SinkHarness({
  body = SINK_BODY,
  initialProposal = null,
  onChange = () => {},
  onDismiss,
  onStand,
  editable = true,
  overlayOpen = false,
  inertWrap = false,
  onReady,
  continuation,
}: {
  body?: string;
  initialProposal?: SinkProposal | null;
  onChange?: (body: string) => void;
  onDismiss?: () => void;
  onStand?: (set: (proposal: SinkProposal | null) => void) => void;
  editable?: boolean;
  overlayOpen?: boolean;
  inertWrap?: boolean;
  onReady?: (editor: Editor | null) => void;
  continuation?: Continuation;
}) {
  const [proposal, setProposal] = useState<SinkProposal | null>(initialProposal);
  useEffect(() => {
    onStand?.(setProposal);
  }, [onStand]);
  const sink: SinkController = {
    proposal,
    canInsert: proposal === null,
    canReplace: proposal?.kind === "replace",
    propose: () => {},
    dismiss: () => {
      onDismiss?.();
      setProposal(null);
    },
  };
  const face = (
    <SceneEditor
      body={body}
      onChange={onChange}
      label="Szenenprosa"
      sink={sink}
      editable={editable}
      overlayOpen={overlayOpen}
      {...(onReady !== undefined ? { onReady } : {})}
      {...(continuation !== undefined ? { continuation } : {})}
    />
  );
  if (!inertWrap) return face;
  return (
    <div
      ref={(node) => {
        node?.setAttribute("inert", "");
      }}
    >
      {face}
    </div>
  );
}

describe("the sink proposal preview — doc-untouched ghost, exact reject (stage 2, spec 8.3/8.6)", () => {
  it("an insert proposal ghosts inline at the caret and leaves the document byte-identical", async () => {
    const onChange = vi.fn();
    let instance: Editor | null = null;
    let stand: ((proposal: SinkProposal | null) => void) | undefined;
    render(
      <SinkHarness
        onChange={onChange}
        onStand={(set) => {
          stand = set;
        }}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const box = await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    const caret = textPosition(editor, "Nebel") - 1;
    act(() => {
      editor.commands.setTextSelection({ from: caret, to: caret });
    });
    const before = sceneTextFromDoc(editor.getJSON());
    act(() => {
      stand?.(sinkProposal(caret, caret, "insert"));
    });
    const ghost = await screen.findByTestId("sink-ghost");
    expect(ghost.textContent).toContain("Die Sonne");
    expect(box.contains(ghost)).toBe(true);
    expect(sceneTextFromDoc(editor.getJSON())).toBe(before);
    expect(onChange).not.toHaveBeenCalled();
  });

  it("a replace proposal ghosts over the struck original and leaves the document byte-identical", async () => {
    const onChange = vi.fn();
    let instance: Editor | null = null;
    let stand: ((proposal: SinkProposal | null) => void) | undefined;
    render(
      <SinkHarness
        onChange={onChange}
        onStand={(set) => {
          stand = set;
        }}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const box = await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    const from = textPosition(editor, "Nebel") - 1;
    const to = from + "Nebel".length;
    act(() => {
      editor.commands.setTextSelection({ from, to });
    });
    act(() => {
      stand?.(sinkProposal(from, to, "replace"));
    });
    const ghost = await screen.findByTestId("sink-ghost");
    expect(ghost.textContent).toContain("Die Sonne");
    const struck = box.querySelector(".sink-struck");
    expect(struck?.textContent).toBe("Nebel");
    // Tile 2's order: the ghost stands before the struck original.
    expect(ghost.compareDocumentPosition(struck as Node) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(sceneTextFromDoc(editor.getJSON())).toBe(SINK_BODY);
    expect(onChange).not.toHaveBeenCalled();
  });

  it("block content at an insert caret renders as blocks in the ghost, still doc-untouched", async () => {
    let instance: Editor | null = null;
    let stand: ((proposal: SinkProposal | null) => void) | undefined;
    render(
      <SinkHarness
        onStand={(set) => {
          stand = set;
        }}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    const caret = textPosition(editor, "Nebel") - 1;
    act(() => {
      stand?.(sinkProposal(caret, caret, "insert", "- eins\n- zwei"));
    });
    const ghost = await screen.findByTestId("sink-ghost");
    expect(ghost.textContent).toContain("eins");
    expect(ghost.textContent).toContain("zwei");
    expect(sceneTextFromDoc(editor.getJSON())).toBe(SINK_BODY);
  });

  it("a two-paragraph insert ends inline like acceptance — last segment unwrapped, gap spacer before it, no <br>", async () => {
    let instance: Editor | null = null;
    let stand: ((proposal: SinkProposal | null) => void) | undefined;
    render(
      <SinkHarness
        onStand={(set) => {
          stand = set;
        }}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    const caret = textPosition(editor, "Nebel") - 1;
    act(() => {
      stand?.(sinkProposal(caret, caret, "insert", "Eins.\n\nZwei."));
    });
    const ghost = await screen.findByTestId("sink-ghost");
    // Preview == accept shaping (spec 8.3/8.4): the open-slice (1,1)
    // accept merges the last answer paragraph INTO the suffix paragraph
    // inline ("Zwei.Nebel" in one paragraph, pinned in the accept
    // matrix), so the preview's last block is unwrapped inline — never
    // a trailing <p>, which would push the suffix onto its own line —
    // and the paragraph gap before it is a block-level spacer, not a
    // <br> joining p1 to p2.
    expect(ghost.querySelector("p")).toBeNull();
    expect(ghost.querySelectorAll("br")).toHaveLength(0);
    expect(ghost.textContent).toContain("Eins.");
    expect(ghost.textContent).toContain("Zwei.");
    const gap = ghost.querySelector("[data-sink-ghost-gap]");
    expect(gap).not.toBeNull();
    expect(gap?.tagName).toBe("DIV");
    expect(gap?.className).toContain("mt-6");
    // DOM order inside the ghost: p1 inline content, then the gap
    // spacer, then p2's inline content ending the ghost — so the
    // suffix scene text after the widget flows on p2's line.
    const children = [...ghost.childNodes];
    const gapIndex = children.indexOf(gap as ChildNode);
    expect(gapIndex).toBeGreaterThan(0);
    const textBeforeGap = children
      .slice(0, gapIndex)
      .map((node) => node.textContent ?? "")
      .join("");
    const textAfterGap = children
      .slice(gapIndex + 1)
      .map((node) => node.textContent ?? "")
      .join("");
    expect(textBeforeGap).toBe("Eins.");
    expect(textAfterGap).toBe("Zwei.");
    // The ghost ends with inline content (its last child is not a
    // block wrapping p2): the suffix after the widget shares p2's line.
    const lastChild = children[children.length - 1];
    expect(lastChild).toBeDefined();
    expect(lastChild!.nodeName).not.toBe("P");
    expect(lastChild!.nodeName).not.toBe("DIV");
    expect(sceneTextFromDoc(editor.getJSON())).toBe(SINK_BODY);
  });

  it("a three-paragraph insert previews the interior as <p> and the last block inline", async () => {
    let instance: Editor | null = null;
    let stand: ((proposal: SinkProposal | null) => void) | undefined;
    render(
      <SinkHarness
        onStand={(set) => {
          stand = set;
        }}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    const caret = textPosition(editor, "Nebel") - 1;
    act(() => {
      stand?.(sinkProposal(caret, caret, "insert", "Eins.\n\nMitte.\n\nZwei."));
    });
    const ghost = await screen.findByTestId("sink-ghost");
    // Only the interior paragraph is a block <p>; the last paragraph
    // stands unwrapped inline (it merges into the suffix on accept),
    // with the block gap spacer between the interior <p> and it.
    const paragraphs = ghost.querySelectorAll("p");
    expect(paragraphs).toHaveLength(1);
    expect(paragraphs[0]!.textContent).toBe("Mitte.");
    expect(ghost.querySelectorAll("br")).toHaveLength(0);
    const gap = ghost.querySelector("[data-sink-ghost-gap]");
    expect(gap).not.toBeNull();
    expect(gap?.tagName).toBe("DIV");
    const children = [...ghost.childNodes];
    const gapIndex = children.indexOf(gap as ChildNode);
    const interiorIndex = children.indexOf(paragraphs[0]!);
    expect(interiorIndex).toBeGreaterThan(0);
    expect(gapIndex).toBeGreaterThan(interiorIndex);
    const textAfterGap = children
      .slice(gapIndex + 1)
      .map((node) => node.textContent ?? "")
      .join("");
    expect(textAfterGap).toBe("Zwei.");
    expect(ghost.textContent).toContain("Eins.");
    expect(sceneTextFromDoc(editor.getJSON())).toBe(SINK_BODY);
  });

  it("a hard break inside one paragraph still previews as a break; a lone paragraph stays inline", async () => {
    let instance: Editor | null = null;
    let stand: ((proposal: SinkProposal | null) => void) | undefined;
    render(
      <SinkHarness
        onStand={(set) => {
          stand = set;
        }}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    const caret = textPosition(editor, "Nebel") - 1;
    act(() => {
      stand?.(sinkProposal(caret, caret, "insert", "One.\nTwo."));
    });
    const ghost = await screen.findByTestId("sink-ghost");
    expect(ghost.querySelector("p")).toBeNull();
    expect(ghost.querySelectorAll("br")).toHaveLength(1);
    act(() => {
      stand?.(sinkProposal(caret, caret, "insert", "One."));
    });
    const single = await screen.findByTestId("sink-ghost");
    expect(single.querySelector("p")).toBeNull();
    expect(single.querySelectorAll("br")).toHaveLength(0);
    expect(single.textContent).toBe("One.");
    expect(sceneTextFromDoc(editor.getJSON())).toBe(SINK_BODY);
  });

  it("the bar renders both buttons with labels, keycaps and the accept aria-keyshortcuts", async () => {
    let instance: Editor | null = null;
    let stand: ((proposal: SinkProposal | null) => void) | undefined;
    render(
      <SinkHarness
        onStand={(set) => {
          stand = set;
        }}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    const caret = textPosition(editor, "Nebel") - 1;
    act(() => {
      stand?.(sinkProposal(caret, caret, "insert"));
    });
    const accept = await screen.findByTestId("sink-accept");
    const reject = screen.getByTestId("sink-reject");
    expect(accept.textContent).toContain(catalogText(de, "writing.chat.acceptProposal"));
    expect(accept.textContent).toContain("Tab");
    expect(accept.getAttribute("aria-keyshortcuts")).toBe(`Tab ${modShortcutKey()}+Enter`);
    expect((accept as HTMLButtonElement).disabled).toBe(false);
    expect(reject.textContent).toContain(catalogText(de, "writing.workspace.ghost.discard"));
    expect(reject.textContent).toContain("Esc");
  });

  it("typing clears the ghost decorations synchronously — no page round-trip owed", async () => {
    let instance: Editor | null = null;
    let stand: ((proposal: SinkProposal | null) => void) | undefined;
    render(
      <SinkHarness
        onStand={(set) => {
          stand = set;
        }}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    const caret = textPosition(editor, "Nebel") - 1;
    act(() => {
      stand?.(sinkProposal(caret, caret, "insert"));
    });
    await screen.findByTestId("sink-ghost");
    // The harness proposal still stands (no dismiss wired to typing here):
    // the clear below is the plugin's own docChanged auto-clear (spec 8.5.2).
    act(() => {
      editor.chain().focus().insertContent("!").run();
    });
    await waitFor(() => expect(screen.queryByTestId("sink-ghost")).toBeNull());
    expect(sceneTextFromDoc(editor.getJSON())).toContain("!");
  });

  it("Esc dismisses and restores the captured selection exactly", async () => {
    const onDismiss = vi.fn();
    let instance: Editor | null = null;
    let stand: ((proposal: SinkProposal | null) => void) | undefined;
    render(
      <SinkHarness
        onDismiss={onDismiss}
        onStand={(set) => {
          stand = set;
        }}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const box = await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    const from = textPosition(editor, "Nebel") - 1;
    const to = from + "Nebel".length;
    act(() => {
      editor.commands.setTextSelection({ from, to });
    });
    act(() => {
      stand?.(sinkProposal(from, to, "replace"));
    });
    await screen.findByTestId("sink-ghost");
    // The writer's caret wandered off the anchor while the proposal stood.
    act(() => {
      editor.commands.setTextSelection({ from: 1, to: 1 });
    });
    fireEvent.keyDown(box, { key: "Escape" });
    expect(onDismiss).toHaveBeenCalledTimes(1);
    expect(editor.state.selection.from).toBe(from);
    expect(editor.state.selection.to).toBe(to);
    expect(screen.queryByTestId("sink-ghost")).toBeNull();
    expect(screen.queryByTestId("sink-accept")).toBeNull();
  });

  it("the reject button dismisses and restores the captured selection exactly", async () => {
    const onDismiss = vi.fn();
    let instance: Editor | null = null;
    let stand: ((proposal: SinkProposal | null) => void) | undefined;
    render(
      <SinkHarness
        onDismiss={onDismiss}
        onStand={(set) => {
          stand = set;
        }}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    const from = textPosition(editor, "Nebel") - 1;
    const to = from + "Nebel".length;
    act(() => {
      stand?.(sinkProposal(from, to, "replace"));
    });
    await screen.findByTestId("sink-ghost");
    act(() => {
      editor.commands.setTextSelection({ from: 1, to: 1 });
    });
    fireEvent.click(screen.getByTestId("sink-reject"));
    expect(onDismiss).toHaveBeenCalledTimes(1);
    expect(editor.state.selection.from).toBe(from);
    expect(editor.state.selection.to).toBe(to);
    expect(screen.queryByTestId("sink-ghost")).toBeNull();
  });

  it("a backward selection is restored backward — creation focus and reject keep anchor/head", async () => {
    const onDismiss = vi.fn();
    let instance: Editor | null = null;
    let stand: ((proposal: SinkProposal | null) => void) | undefined;
    render(
      <SinkHarness
        onDismiss={onDismiss}
        onStand={(set) => {
          stand = set;
        }}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    const from = textPosition(editor, "Nebel") - 1;
    const to = from + "Nebel".length;
    // The writer selected backward: anchor at to, head at from.
    act(() => {
      stand?.(sinkProposal(from, to, "replace", SINK_TEXT, { anchor: to, head: from }));
    });
    await screen.findByTestId("sink-ghost");
    // Creation focus seats the captured selection with its direction.
    expect(editor.state.selection.anchor).toBe(to);
    expect(editor.state.selection.head).toBe(from);
    expect(editor.state.selection.from).toBe(from);
    expect(editor.state.selection.to).toBe(to);
    act(() => {
      editor.commands.setTextSelection({ from: 1, to: 1 });
    });
    fireEvent.click(screen.getByTestId("sink-reject"));
    expect(onDismiss).toHaveBeenCalledTimes(1);
    // Reject restores anchor/head exactly — still backward, so the
    // next Shift+Arrow adjusts the head end the writer moved.
    expect(editor.state.selection.anchor).toBe(to);
    expect(editor.state.selection.head).toBe(from);
    expect(editor.state.selection.from).toBe(from);
    expect(editor.state.selection.to).toBe(to);
    expect(screen.queryByTestId("sink-ghost")).toBeNull();
  });

  it("a locked editor disables accept while the proposal stands", async () => {
    render(
      <SinkHarness editable={false} initialProposal={sinkProposal(5, 5, "insert")} />,
    );
    const accept = await screen.findByTestId("sink-accept");
    expect((accept as HTMLButtonElement).disabled).toBe(true);
  });

  it("the floating formatting bar stands down while a proposal stands", async () => {
    let instance: Editor | null = null;
    let stand: ((proposal: SinkProposal | null) => void) | undefined;
    render(
      <SinkHarness
        onStand={(set) => {
          stand = set;
        }}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    const from = textPosition(editor, "Nebel") - 1;
    const to = from + "Nebel".length;
    act(() => {
      editor.commands.setTextSelection({ from, to });
    });
    await waitFor(() => expect(screen.getByTestId("floating-format-bar")).toBeTruthy());
    act(() => {
      stand?.(sinkProposal(from, to, "replace"));
    });
    await screen.findByTestId("sink-ghost");
    await waitFor(() => expect(screen.queryByTestId("floating-format-bar")).toBeNull());
    expect(screen.getByTestId("sink-accept")).toBeTruthy();
  });

  it("creation focuses the prose at the anchor on the desktop face", async () => {
    let instance: Editor | null = null;
    let stand: ((proposal: SinkProposal | null) => void) | undefined;
    render(
      <SinkHarness
        onStand={(set) => {
          stand = set;
        }}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const box = await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    act(() => {
      editor.commands.focus("end");
    });
    expect(sinkCreationFocusBlocked(editor)).toBe(false);
    const caret = textPosition(editor, "Nebel") - 1;
    act(() => {
      stand?.(sinkProposal(caret, caret, "insert"));
    });
    await waitFor(() => {
      expect(editor.state.selection.from).toBe(caret);
      expect(editor.state.selection.empty).toBe(true);
    });
    await waitFor(() => expect(document.activeElement).toBe(box));
  });

  it("creation never steals focus while the mobile drawer stands (inert editor)", async () => {
    let instance: Editor | null = null;
    let stand: ((proposal: SinkProposal | null) => void) | undefined;
    const { container } = render(
      <>
        <button type="button" data-testid="drawer-door">
          Tür
        </button>
        <SinkHarness
          inertWrap
          onStand={(set) => {
            stand = set;
          }}
          onReady={(editor) => {
            instance = editor;
          }}
        />
      </>,
    );
    const box = container.querySelector('[role="textbox"]') as HTMLElement;
    expect(box).not.toBeNull();
    const editor = await editorOf(() => instance);
    act(() => {
      editor.commands.setTextSelection({ from: 1, to: 1 });
    });
    const door = screen.getByTestId("drawer-door") as HTMLButtonElement;
    door.focus();
    expect(document.activeElement).toBe(door);
    expect(sinkCreationFocusBlocked(editor)).toBe(true);
    const caret = textPosition(editor, "Nebel") - 1;
    act(() => {
      stand?.(sinkProposal(caret, caret, "insert"));
    });
    // The ghost still previews (decorations are not focus), but the focus
    // guard holds: the drawer keeps the floor and the selection stays put.
    await screen.findByTestId("sink-ghost");
    expect(document.activeElement).toBe(door);
    expect(editor.state.selection.from).toBe(1);
  });

  it("the accept button splices the proposal, dismisses first, and lands the caret after it", async () => {
    const order: string[] = [];
    let instance: Editor | null = null;
    let stand: ((proposal: SinkProposal | null) => void) | undefined;
    render(
      <SinkHarness
        onChange={() => {
          order.push("change");
        }}
        onDismiss={() => {
          order.push("dismiss");
        }}
        onStand={(set) => {
          stand = set;
        }}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    const caret = textPosition(editor, "Nebel") - 1;
    act(() => {
      stand?.(sinkProposal(caret, caret, "insert"));
    });
    fireEvent.click(await screen.findByTestId("sink-accept"));
    // Dismiss-first (spec 8.4): the emission already finds nothing standing.
    expect(order).toEqual(["dismiss", "change"]);
    expect(sceneTextFromDoc(editor.getJSON())).toBe(
      "Der Die Sonne hob sich über den See.Nebel kam von See.",
    );
    expect(editor.state.selection.empty).toBe(true);
    const $pos = editor.state.doc.resolve(editor.state.selection.from);
    expect($pos.parent.textBetween(0, $pos.parentOffset).endsWith("über den See.")).toBe(true);
    expect(
      $pos.parent.textBetween($pos.parentOffset, $pos.parent.content.size).startsWith("Nebel"),
    ).toBe(true);
    await waitFor(() => expect(screen.queryByTestId("sink-ghost")).toBeNull());
  });

  it("an accept whose transaction cannot build leaves the proposal standing, nothing dispatched", async () => {
    const onChange = vi.fn();
    const onDismiss = vi.fn();
    let instance: Editor | null = null;
    let stand: ((proposal: SinkProposal | null) => void) | undefined;
    render(
      <SinkHarness
        onChange={onChange}
        onDismiss={onDismiss}
        onStand={(set) => {
          stand = set;
        }}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const box = await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    const caret = textPosition(editor, "Nebel") - 1;
    act(() => {
      stand?.(sinkProposal(caret, caret, "insert"));
    });
    await screen.findByTestId("sink-ghost");
    // The document shrinks under the standing proposal (the harness
    // keeps it standing): the anchor is now out of document, so the
    // builder throws — before the dismiss, so nothing is dispatched
    // and the proposal is never dropped.
    act(() => {
      editor.commands.setContent("");
    });
    expect(sceneTextFromDoc(editor.getJSON())).toBe("");
    onChange.mockClear();
    onDismiss.mockClear();
    fireEvent.keyDown(box, { key: "Tab" });
    expect(onDismiss).not.toHaveBeenCalled();
    expect(onChange).not.toHaveBeenCalled();
    expect(sceneTextFromDoc(editor.getJSON())).toBe("");
  });
});

describe("the sink acceptance transaction — one open-slice splice, one undo step (stage 2, spec 8.4)", () => {
  /** Document position `offset` characters into the `occurrence`-th match. */
  function textDocPos(editor: Editor, text: string, offset: number, occurrence = 0): number {
    let seen = -1;
    let found = -1;
    editor.state.doc.descendants((node, at) => {
      if (found !== -1) return false;
      if (node.isText && node.text != null) {
        let index = node.text.indexOf(text);
        while (index !== -1) {
          seen += 1;
          if (seen === occurrence) {
            found = at + index + offset;
            return false;
          }
          index = node.text.indexOf(text, index + 1);
        }
      }
      return true;
    });
    if (found === -1) throw new Error(`text not found: ${text}`);
    return found;
  }

  function caretContext(editor: Editor): { before: string; after: string; tail: string } {
    const $pos = editor.state.doc.resolve(editor.state.selection.from);
    const tail = editor.state.doc
      .textBetween(editor.state.selection.from, editor.state.doc.content.size)
      .slice(0, 40);
    if ($pos.depth === 0) return { before: "", after: "", tail };
    return {
      before: $pos.parent.textBetween(Math.max(0, $pos.parentOffset - 40), $pos.parentOffset),
      after: $pos.parent.textBetween(
        $pos.parentOffset,
        Math.min($pos.parent.content.size, $pos.parentOffset + 40),
      ),
      tail,
    };
  }

  async function mountBareEditor(body: string): Promise<Editor> {
    let instance: Editor | null = null;
    render(
      <SceneEditor
        body={body}
        onChange={() => {}}
        label="Szenenprosa"
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    await screen.findByRole("textbox");
    return editorOf(() => instance);
  }

  interface MatrixRow {
    name: string;
    body: string;
    answer: string;
    kind: "insert" | "replace";
    anchor: (editor: Editor) => [number, number];
    expected: string;
    caretBefore: string;
    caretAfter: string;
    caretTail?: string;
    caretInTrailingEmptyPara?: boolean;
    undoRestores?: boolean;
  }

  const DER = "Der Nebel kam von See.";
  const LIST_BODY = "- alpha beta gamma\n- delta";
  const TWO_SATZ = "Satz eins hier.\n\nSatz zwei hier.";
  const beforeNebel = (editor: Editor): [number, number] => {
    const p = textDocPos(editor, "Nebel", 0);
    return [p, p];
  };
  const atParaEnd = (editor: Editor): [number, number] => {
    const p = textDocPos(editor, "See.", 4);
    return [p, p];
  };
  const inBeta = (editor: Editor): [number, number] => {
    const p = textDocPos(editor, "beta", 0);
    return [p, p];
  };
  const spanAnchor = (editor: Editor): [number, number] => [
    textDocPos(editor, "Alpha Satz.", 6),
    textDocPos(editor, "Beta Satz.", 5),
  ];
  const wholeFirstPara = (editor: Editor): [number, number] => [
    textDocPos(editor, "Satz eins hier.", 0),
    textDocPos(editor, "Satz eins hier.", 15),
  ];

  const MATRIX: MatrixRow[] = [
    {
      name: "mid-paragraph insert merges into the paragraph (tile 3)",
      body: DER,
      answer: "Die Sonne hob sich.",
      kind: "insert",
      anchor: beforeNebel,
      expected: "Der Die Sonne hob sich.Nebel kam von See.",
      caretBefore: "Die Sonne hob sich.",
      caretAfter: "Nebel",
    },
    {
      name: "paragraph-end insert",
      body: DER,
      answer: "Mehr Text.",
      kind: "insert",
      anchor: atParaEnd,
      expected: "Der Nebel kam von See.Mehr Text.",
      caretBefore: "Mehr Text.",
      caretAfter: "",
    },
    {
      name: "mid-paragraph replace",
      body: DER,
      answer: "Sonne",
      kind: "replace",
      anchor: (editor) => {
        const a = textDocPos(editor, "Nebel", 0);
        return [a, a + 5];
      },
      expected: "Der Sonne kam von See.",
      caretBefore: "Der Sonne",
      caretAfter: " kam",
    },
    {
      name: "whole-paragraph replace",
      body: TWO_SATZ,
      answer: "Neuer Satz.",
      kind: "replace",
      anchor: wholeFirstPara,
      expected: "Neuer Satz.\n\nSatz zwei hier.",
      caretBefore: "Neuer Satz.",
      caretAfter: "",
    },
    {
      name: "multi-paragraph answer at a mid-paragraph caret",
      body: DER,
      answer: "Eins.\n\nZwei.",
      kind: "insert",
      anchor: beforeNebel,
      expected: "Der Eins.\n\nZwei.Nebel kam von See.",
      caretBefore: "Zwei.",
      caretAfter: "Nebel",
    },
    {
      name: "list-bearing answer at a paragraph caret",
      body: DER,
      answer: "- eins\n- zwei",
      kind: "insert",
      anchor: beforeNebel,
      expected: "Der\n\n- eins\n- zwei\n\nNebel kam von See.",
      caretBefore: "",
      caretAfter: "Nebel kam von See.",
    },
    {
      name: "paragraph answer with the caret inside a list item",
      body: LIST_BODY,
      answer: "X Y.",
      kind: "insert",
      anchor: inBeta,
      expected: "- alpha X Y.beta gamma\n- delta",
      caretBefore: "alpha X Y.",
      caretAfter: "beta gamma",
    },
    {
      name: "list answer with the caret inside a list item",
      body: LIST_BODY,
      answer: "- eins\n- zwei",
      kind: "insert",
      anchor: inBeta,
      expected: "- alpha\n\n    - eins\n    - zwei\n\n    beta gamma\n- delta",
      caretBefore: "",
      caretAfter: "beta gamma",
    },
    {
      name: "thematic-break answer at a paragraph caret",
      body: DER,
      answer: "---",
      kind: "insert",
      anchor: beforeNebel,
      expected: "Der\n\n---\n\nNebel kam von See.",
      caretBefore: "",
      caretAfter: "Nebel kam von See.",
    },
    {
      name: "thematic-break answer inside a list item",
      body: LIST_BODY,
      answer: "---",
      kind: "insert",
      anchor: inBeta,
      expected: "- alpha\n\n    ---\n\n    beta gamma\n- delta",
      caretBefore: "",
      caretAfter: "beta gamma",
    },
    {
      name: "selection spanning two paragraphs, paragraph answer",
      body: "Alpha Satz.\n\nBeta Satz.",
      answer: "Mitte.",
      kind: "replace",
      anchor: spanAnchor,
      expected: "Alpha Mitte.Satz.",
      caretBefore: "Alpha Mitte.",
      caretAfter: "Satz.",
    },
    {
      name: "selection spanning two paragraphs, list answer",
      body: "Alpha Satz.\n\nBeta Satz.",
      answer: "- eins\n- zwei",
      kind: "replace",
      anchor: spanAnchor,
      expected: "Alpha\n\n- eins\n- zwei\n\nSatz.",
      caretBefore: "",
      caretAfter: "Satz.",
    },
    {
      name: "empty scene, paragraph answer",
      body: "",
      answer: "Text im Leeren.",
      kind: "insert",
      anchor: () => [1, 1],
      expected: "Text im Leeren.",
      caretBefore: "Text im Leeren.",
      caretAfter: "",
    },
    {
      name: "empty scene, list answer",
      body: "",
      answer: "- eins\n- zwei",
      kind: "insert",
      anchor: () => [1, 1],
      expected: "- eins\n- zwei",
      caretBefore: "",
      caretAfter: "",
      caretInTrailingEmptyPara: true,
    },
    {
      name: "mixed answer (paragraph, list, paragraph) at a paragraph caret",
      body: DER,
      answer: "Anfang.\n\n- eins\n- zwei\n\nEnde.",
      kind: "insert",
      anchor: beforeNebel,
      expected: "Der Anfang.\n\n- eins\n- zwei\n\nEnde.Nebel kam von See.",
      caretBefore: "Ende.",
      caretAfter: "Nebel",
    },
    {
      name: "whole-paragraph replace with a list answer",
      body: TWO_SATZ,
      answer: "- eins\n- zwei",
      kind: "replace",
      anchor: wholeFirstPara,
      expected: "- eins\n- zwei\n\nSatz zwei hier.",
      caretBefore: "",
      caretAfter: "",
      caretTail: "Satz zwei hier.",
    },
    {
      name: "paragraph-end list insert",
      body: DER,
      answer: "- eins\n- zwei",
      kind: "insert",
      anchor: atParaEnd,
      expected: "Der Nebel kam von See.\n\n- eins\n- zwei",
      caretBefore: "",
      caretAfter: "",
      caretInTrailingEmptyPara: true,
    },
    {
      name: "list answer at the paragraph start",
      body: DER,
      answer: "- eins\n- zwei",
      kind: "insert",
      anchor: (editor) => {
        const p = textDocPos(editor, "Der", 0);
        return [p, p];
      },
      expected: "- eins\n- zwei\n\nDer Nebel kam von See.",
      caretBefore: "",
      caretAfter: "Der Nebel kam von See.",
    },
    {
      name: "document-start paragraph insert",
      body: DER,
      answer: "Vorwort. ",
      kind: "insert",
      anchor: (editor) => {
        const p = textDocPos(editor, "Der", 0);
        return [p, p];
      },
      expected: "Vorwort.Der Nebel kam von See.",
      caretBefore: "Vorwort.",
      caretAfter: "Der Nebel",
    },
    {
      name: "whitespace-only answer splices nothing",
      body: DER,
      answer: "   ",
      kind: "insert",
      anchor: beforeNebel,
      expected: DER,
      caretBefore: "Der ",
      caretAfter: "Nebel",
    },
    {
      name: "partial-range replace inside a list item, paragraph answer",
      body: LIST_BODY,
      answer: "X Y.",
      kind: "replace",
      anchor: (editor) => {
        const a = textDocPos(editor, "beta", 0);
        return [a, a + 4];
      },
      expected: "- alpha X Y. gamma\n- delta",
      caretBefore: "alpha X Y.",
      caretAfter: " gamma",
      undoRestores: true,
    },
    {
      name: "mixed-edge answer, paragraph first and list last, at a paragraph caret",
      body: DER,
      answer: "Anfang.\n\n- eins\n- zwei",
      kind: "insert",
      anchor: beforeNebel,
      expected: "Der Anfang.\n\n- eins\n- zwei\n\nNebel kam von See.",
      caretBefore: "",
      caretAfter: "Nebel kam von See.",
      undoRestores: true,
    },
    {
      // Coordinator ruling (fix round 2): the builder's PM-fit bytes are
      // the pin here — the ghost previews these blocks standing in the
      // flow, and ReplaceStep fitting (the clipboard path's own) joins
      // the open start into the left half at the split boundary but does
      // not join the open end into the right suffix at a doc-level
      // boundary, so "Ende." stands as its own paragraph.
      name: "mixed-edge answer, list first and paragraph last, at a paragraph caret",
      body: DER,
      answer: "- eins\n- zwei\n\nEnde.",
      kind: "insert",
      anchor: beforeNebel,
      expected: "Der\n\n- eins\n- zwei\n\nEnde.\n\nNebel kam von See.",
      caretBefore: "",
      caretAfter: "Nebel kam von See.",
      undoRestores: true,
    },
    {
      // Round-trip stability (fix round 2 ruling): the splice's suffix
      // remainder would begin with a space as its own paragraph, which
      // reparsing trims — buildSinkAccept deletes that leading run in
      // the same transaction, so these bytes reparse to themselves
      // (asserted for every row by the loop's round-trip check).
      name: "mid-paragraph partial-range replace with a list answer",
      body: DER,
      answer: "- eins\n- zwei",
      kind: "replace",
      anchor: (editor) => {
        const a = textDocPos(editor, "Nebel", 0);
        return [a, a + 5];
      },
      expected: "Der\n\n- eins\n- zwei\n\nkam von See.",
      caretBefore: "",
      caretAfter: "kam von See.",
      undoRestores: true,
    },
    {
      // Document-boundary anchors (HeyDeer fix 1): Select All freezes
      // 0..size; no split may run at either document edge, and the
      // whole captured range is replaced in the one transaction.
      name: "whole-document replace with a list answer (Select All)",
      body: DER,
      answer: "- eins\n- zwei",
      kind: "replace",
      anchor: (editor) => [0, editor.state.doc.content.size],
      expected: "- eins\n- zwei",
      caretBefore: "",
      caretAfter: "",
      undoRestores: true,
    },
    {
      name: "whole-document replace with a thematic-break answer (Select All)",
      body: DER,
      answer: "---",
      kind: "replace",
      anchor: (editor) => [0, editor.state.doc.content.size],
      expected: "---",
      caretBefore: "",
      caretAfter: "",
      undoRestores: true,
    },
    {
      name: "whole-document replace with a paragraph answer (Select All, regression pin)",
      body: DER,
      answer: "Neuer Satz.",
      kind: "replace",
      anchor: (editor) => [0, editor.state.doc.content.size],
      expected: "Neuer Satz.",
      caretBefore: "",
      caretAfter: "",
      undoRestores: true,
    },
    {
      // from == 0 only: the leading partial block is replaced whole;
      // the suffix remainder keeps its prose (leading space deleted
      // in-transaction, the round-trip rule above).
      name: "from-document-start partial replace with a list answer",
      body: DER,
      answer: "- eins\n- zwei",
      kind: "replace",
      anchor: (editor) => [0, textDocPos(editor, "Der", 3)],
      expected: "- eins\n- zwei\n\nNebel kam von See.",
      caretBefore: "",
      caretAfter: "Nebel kam von See.",
      undoRestores: true,
    },
    {
      // to == size only: the trailing partial block is replaced whole.
      name: "to-document-end partial replace with a list answer",
      body: DER,
      answer: "- eins\n- zwei",
      kind: "replace",
      anchor: (editor) => [textDocPos(editor, "von", 3), editor.state.doc.content.size],
      expected: "Der Nebel kam von\n\n- eins\n- zwei",
      caretBefore: "",
      caretAfter: "",
      undoRestores: true,
    },
    {
      // Insert doors freeze the head: a backward Select All leaves the
      // head at 0 (and a forward one at size) — neither may split.
      name: "list insert at the document start (head 0)",
      body: DER,
      answer: "- eins\n- zwei",
      kind: "insert",
      anchor: () => [0, 0],
      expected: "- eins\n- zwei\n\nDer Nebel kam von See.",
      caretBefore: "",
      caretAfter: "",
      undoRestores: true,
    },
    {
      name: "list insert at the document end (head size)",
      body: DER,
      answer: "- eins\n- zwei",
      kind: "insert",
      anchor: (editor) => {
        const size = editor.state.doc.content.size;
        return [size, size];
      },
      expected: "Der Nebel kam von See.\n\n- eins\n- zwei",
      caretBefore: "",
      caretAfter: "",
      undoRestores: true,
    },
  ];

  for (const row of MATRIX) {
    it(`accept matrix: ${row.name}`, async () => {
      const editor = await mountBareEditor(row.body);
      const [from, to] = row.anchor(editor);
      act(() => {
        editor.view.dispatch(buildSinkAccept(editor, sinkProposal(from, to, row.kind, row.answer)));
      });
      const bytes = sceneTextFromDoc(editor.getJSON());
      expect(bytes).toBe(row.expected);
      // Canonical stability: the accepted bytes reparse to themselves —
      // a non-round-tripping splice would reload as different prose.
      expect(sceneTextFromDoc(sceneDocFromText(bytes))).toBe(bytes);
      expect(editor.state.selection.empty).toBe(true);
      if (row.caretInTrailingEmptyPara === true) {
        // The split path leaves its trailing half standing as an empty
        // paragraph (invisible in the canonical bytes): the caret rests
        // inside it, at the document's end.
        expect(editor.state.selection.from).toBe(editor.state.doc.content.size - 1);
        const $pos = editor.state.doc.resolve(editor.state.selection.from);
        expect($pos.parent.content.size).toBe(0);
      } else {
        const ctx = caretContext(editor);
        expect(ctx.before.endsWith(row.caretBefore)).toBe(true);
        if (row.caretTail !== undefined) {
          expect(ctx.tail.startsWith(row.caretTail)).toBe(true);
        } else {
          expect(ctx.after.startsWith(row.caretAfter)).toBe(true);
        }
        if (row.caretBefore === "") expect(ctx.before).toBe("");
      }
      if (row.undoRestores === true) {
        // One history event: a single undo restores the prior body whole.
        expect(editor.commands.undo()).toBe(true);
        expect(sceneTextFromDoc(editor.getJSON())).toBe(row.body);
      }
    });
  }
});

describe("the sink acceptance handling — dismiss-first, locks, keyboard, voice (stage 2, spec 8.4/8.6/8.8)", () => {
  it("history grouping: type a character, accept within 500 ms — one undo reverts only the accept", async () => {
    let instance: Editor | null = null;
    let stand: ((proposal: SinkProposal | null) => void) | undefined;
    render(
      <SinkHarness
        onStand={(set) => {
          stand = set;
        }}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    act(() => {
      editor.commands.focus("end");
    });
    act(() => {
      editor.chain().insertContent("!").run();
    });
    const anchor = editor.state.selection.from;
    act(() => {
      stand?.(sinkProposal(anchor, anchor, "insert"));
    });
    await screen.findByTestId("sink-accept");
    // The clock prosemirror-history reads (tr.time = Date.now()): hold the
    // accept 100 ms after the typed character, inside its grouping window —
    // closeHistory must still open the accept's own history event.
    const now = Date.now();
    const spy = vi.spyOn(Date, "now").mockImplementation(() => now + 100);
    try {
      fireEvent.click(screen.getByTestId("sink-accept"));
      expect(sceneTextFromDoc(editor.getJSON())).toBe(`${SINK_BODY}!${SINK_TEXT}`);
      expect(editor.commands.undo()).toBe(true);
      expect(sceneTextFromDoc(editor.getJSON())).toBe(`${SINK_BODY}!`);
      expect(editor.commands.undo()).toBe(true);
      expect(sceneTextFromDoc(editor.getJSON())).toBe(SINK_BODY);
    } finally {
      spy.mockRestore();
    }
  });

  it("locked refusal: button, Tab and Mod+Enter all perform nothing while the proposal stands", async () => {
    const onChange = vi.fn();
    const onDismiss = vi.fn();
    let instance: Editor | null = null;
    render(
      <SinkHarness
        editable={false}
        initialProposal={sinkProposal(5, 5, "insert")}
        onChange={onChange}
        onDismiss={onDismiss}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const box = await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    const accept = await screen.findByTestId("sink-accept");
    expect((accept as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(accept);
    fireEvent.keyDown(box, { key: "Tab" });
    fireEvent.keyDown(box, { key: "Enter", ctrlKey: true });
    expect(onDismiss).not.toHaveBeenCalled();
    expect(onChange).not.toHaveBeenCalled();
    expect(sceneTextFromDoc(editor.getJSON())).toBe(SINK_BODY);
    expect(screen.getByTestId("sink-ghost")).toBeTruthy();
  });

  it("Tab accepts while the proposal stands in the prose", async () => {
    const onDismiss = vi.fn();
    let instance: Editor | null = null;
    let stand: ((proposal: SinkProposal | null) => void) | undefined;
    render(
      <SinkHarness
        onDismiss={onDismiss}
        onStand={(set) => {
          stand = set;
        }}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const box = await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    const caret = textPosition(editor, "Nebel") - 1;
    act(() => {
      stand?.(sinkProposal(caret, caret, "insert"));
    });
    await screen.findByTestId("sink-ghost");
    fireEvent.keyDown(box, { key: "Tab" });
    expect(onDismiss).toHaveBeenCalledTimes(1);
    expect(sceneTextFromDoc(editor.getJSON())).toBe(`Der ${SINK_TEXT}Nebel kam von See.`);
  });

  it("Mod+Enter accepts while the proposal stands in the prose", async () => {
    const onDismiss = vi.fn();
    let instance: Editor | null = null;
    let stand: ((proposal: SinkProposal | null) => void) | undefined;
    render(
      <SinkHarness
        onDismiss={onDismiss}
        onStand={(set) => {
          stand = set;
        }}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const box = await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    const caret = textPosition(editor, "Nebel") - 1;
    act(() => {
      stand?.(sinkProposal(caret, caret, "insert"));
    });
    await screen.findByTestId("sink-ghost");
    fireEvent.keyDown(box, { key: "Enter", ctrlKey: true });
    expect(onDismiss).toHaveBeenCalledTimes(1);
    expect(sceneTextFromDoc(editor.getJSON())).toBe(`Der ${SINK_TEXT}Nebel kam von See.`);
  });

  it("Tab stands down while a foreground overlay owns the keyboard", async () => {
    const onDismiss = vi.fn();
    let instance: Editor | null = null;
    render(
      <SinkHarness
        overlayOpen
        initialProposal={sinkProposal(5, 5, "insert")}
        onDismiss={onDismiss}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const box = await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    fireEvent.keyDown(box, { key: "Tab" });
    expect(onDismiss).not.toHaveBeenCalled();
    expect(sceneTextFromDoc(editor.getJSON())).toBe(SINK_BODY);
    expect(screen.getByTestId("sink-ghost")).toBeTruthy();
  });

  it("while a sink stands, Tab accepts the sink — the continuation ghost waits (spec 8.8)", async () => {
    const ghostDismiss = vi.fn();
    const continuation: Continuation = {
      phase: "pending",
      text: "Geisterwort.",
      errorCode: null,
      start: () => {},
      dismiss: ghostDismiss,
      retry: () => {},
    };
    let instance: Editor | null = null;
    let stand: ((proposal: SinkProposal | null) => void) | undefined;
    render(
      <SinkHarness
        continuation={continuation}
        onStand={(set) => {
          stand = set;
        }}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const box = await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    const caret = textPosition(editor, "Nebel") - 1;
    act(() => {
      stand?.(sinkProposal(caret, caret, "insert"));
    });
    await screen.findByTestId("sink-ghost");
    fireEvent.keyDown(box, { key: "Tab" });
    expect(sceneTextFromDoc(editor.getJSON())).toBe(`Der ${SINK_TEXT}Nebel kam von See.`);
    expect(ghostDismiss).not.toHaveBeenCalled();
  });

  it("while a sink stands, Esc rejects the sink — the ghost waits (spec 8.8)", async () => {
    const ghostDismiss = vi.fn();
    const sinkDismissSpy = vi.fn();
    const continuation: Continuation = {
      phase: "pending",
      text: "Geisterwort.",
      errorCode: null,
      start: () => {},
      dismiss: ghostDismiss,
      retry: () => {},
    };
    let instance: Editor | null = null;
    let stand: ((proposal: SinkProposal | null) => void) | undefined;
    render(
      <SinkHarness
        continuation={continuation}
        onDismiss={sinkDismissSpy}
        onStand={(set) => {
          stand = set;
        }}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const box = await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    const caret = textPosition(editor, "Nebel") - 1;
    act(() => {
      stand?.(sinkProposal(caret, caret, "insert"));
    });
    await screen.findByTestId("sink-ghost");
    fireEvent.keyDown(box, { key: "Escape" });
    expect(sinkDismissSpy).toHaveBeenCalledTimes(1);
    expect(ghostDismiss).not.toHaveBeenCalled();
    expect(sceneTextFromDoc(editor.getJSON())).toBe(SINK_BODY);
    await waitFor(() => expect(screen.queryByTestId("sink-ghost")).toBeNull());
  });

  it("the sink voice: empty at mount, ready standing, rejected at Esc, ready again, accepted at accept", async () => {
    let instance: Editor | null = null;
    let stand: ((proposal: SinkProposal | null) => void) | undefined;
    render(
      <SinkHarness
        onStand={(set) => {
          stand = set;
        }}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    const voice = screen.getByTestId("sink-announcement");
    expect(voice.textContent).toBe("");
    const box = await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    const caret = textPosition(editor, "Nebel") - 1;
    act(() => {
      stand?.(sinkProposal(caret, caret, "insert"));
    });
    await waitFor(() => {
      expect(voice.textContent).toBe(catalogText(de, "writing.chat.sinkReady"));
    });
    // The preview and the bar are not live regions (spec 8.6).
    expect(screen.getByTestId("sink-ghost").getAttribute("role")).toBeNull();
    expect(screen.getByTestId("sink-bar").getAttribute("aria-live")).toBeNull();
    fireEvent.keyDown(box, { key: "Escape" });
    await waitFor(() => {
      expect(voice.textContent).toBe(catalogText(de, "writing.chat.sinkRejected"));
    });
    act(() => {
      stand?.(sinkProposal(caret, caret, "insert"));
    });
    await waitFor(() => {
      expect(voice.textContent).toBe(catalogText(de, "writing.chat.sinkReady"));
    });
    fireEvent.click(await screen.findByTestId("sink-accept"));
    await waitFor(() => {
      expect(voice.textContent).toBe(catalogText(de, "writing.chat.sinkAccepted"));
    });
  });

  it("a dismissal that is neither accept nor reject clears the voice silently", async () => {
    let instance: Editor | null = null;
    let stand: ((proposal: SinkProposal | null) => void) | undefined;
    render(
      <SinkHarness
        onStand={(set) => {
          stand = set;
        }}
        onReady={(editor) => {
          instance = editor;
        }}
      />,
    );
    await screen.findByRole("textbox");
    const editor = await editorOf(() => instance);
    const caret = textPosition(editor, "Nebel") - 1;
    act(() => {
      stand?.(sinkProposal(caret, caret, "insert"));
    });
    await waitFor(() => {
      expect(screen.getByTestId("sink-announcement").textContent).toBe(
        catalogText(de, "writing.chat.sinkReady"),
      );
    });
    // The page dismissing without an outcome (typing/scene/zen/continuation
    // retirement all land here) clears the words, so the next standing's
    // identical sentence is a change again.
    act(() => {
      stand?.(null);
    });
    await waitFor(() => {
      expect(screen.getByTestId("sink-announcement").textContent).toBe("");
    });
  });
});

describe("the rewrite door — selection-bar entry and instruction popover (2.2)", () => {
  async function mountRewrite(
    body: string,
    props: { onRewrite?: (request: RewriteRequest) => Promise<RewriteOutcome>; sink?: SinkController } = {},
  ) {
    let instance: Editor | null = null;
    render(
      <SceneEditor
        body={body}
        onChange={() => {}}
        label="Prosa"
        onReady={(editor) => {
          instance = editor;
        }}
        {...(props.onRewrite !== undefined ? { onRewrite: props.onRewrite } : {})}
        {...(props.sink !== undefined ? { sink: props.sink } : {})}
      />,
    );
    await screen.findByRole("textbox");
    return editorOf(() => instance);
  }

  it("offers Rewrite only while a selection stands — and never without the page door", async () => {
    const onRewrite = vi.fn(async (): Promise<RewriteOutcome> => ({ kind: "created" }));
    const editor = await mountRewrite("Ein Satz zum Umschreiben.", { onRewrite });
    // Empty caret: no entry (the bar itself stands away).
    expect(screen.queryByTestId("rewrite-door")).toBeNull();
    act(() => {
      editor.commands.setTextSelection({ from: 1, to: 9 });
    });
    expect(screen.getByTestId("rewrite-door")).toBeTruthy();
    expect(
      within(screen.getByTestId("floating-format-bar")).getByRole("button", {
        name: catalogText(de, "writing.workspace.proposals.rewrite"),
      }),
    ).toBeTruthy();
    act(() => {
      editor.commands.setTextSelection(1);
    });
    await waitFor(() => expect(screen.queryByTestId("rewrite-door")).toBeNull());

    cleanup();
    const bare = await mountRewrite("Ein Satz zum Umschreiben.");
    act(() => {
      bare.commands.setTextSelection({ from: 1, to: 9 });
    });
    await screen.findByTestId("floating-format-bar");
    expect(screen.queryByTestId("rewrite-door")).toBeNull();
  });

  it("never competes with a standing sink proposal", async () => {
    const sink: SinkController = {
      proposal: sinkProposal(1, 10, "insert"),
      canInsert: false,
      canReplace: false,
      propose: () => {},
      dismiss: () => {},
    };
    const editor = await mountRewrite(SINK_BODY, {
      onRewrite: async (): Promise<RewriteOutcome> => ({ kind: "created" }),
      sink,
    });
    act(() => {
      editor.commands.setTextSelection({ from: 1, to: 9 });
    });
    // The sink gate stands the whole floating bar down — Rewrite with it.
    await waitFor(() => expect(screen.queryByTestId("floating-format-bar")).toBeNull());
    expect(screen.queryByTestId("rewrite-door")).toBeNull();
  });

  it("popover: tone segment, instruction, cancel — then generate with the captured passage", async () => {
    const onRewrite = vi.fn(async (_request: RewriteRequest): Promise<RewriteOutcome> => ({
      kind: "created",
    }));
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    const editor = await mountRewrite("Ein Satz zum Umschreiben.", { onRewrite });
    act(() => {
      editor.commands.setTextSelection({ from: 1, to: 9 });
    });
    await user.click(screen.getByTestId("rewrite-door"));

    const dialog = screen.getByRole("dialog", {
      name: catalogText(de, "writing.workspace.proposals.rewriteSelection"),
    });
    expect(within(dialog).getByTestId("rewrite-tone-neutral")).toBeTruthy();
    expect(within(dialog).getByTestId("rewrite-tone-laconic")).toBeTruthy();
    const poetic = within(dialog).getByTestId("rewrite-tone-poetic");
    expect(poetic.getAttribute("aria-pressed")).toBe("false");
    await user.click(poetic);
    expect(poetic.getAttribute("aria-pressed")).toBe("true");

    // Cancel closes without asking the page.
    await user.click(
      within(dialog).getByRole("button", {
        name: catalogText(de, "writing.workspace.proposals.cancel"),
      }),
    );
    await waitFor(() => expect(screen.queryByTestId("rewrite-popover")).toBeNull());
    expect(onRewrite).not.toHaveBeenCalled();

    // Reopen (the selection stood through the popover), word the instruction,
    // generate: the page receives the captured passage byte-exact.
    await user.click(screen.getByTestId("rewrite-door"));
    const reopened = screen.getByTestId("rewrite-popover");
    await user.click(within(reopened).getByTestId("rewrite-tone-poetic"));
    fireEvent.change(within(reopened).getByTestId("rewrite-instruction"), {
      target: { value: "knapper formulieren" },
    });
    await user.click(
      within(reopened).getByRole("button", {
        name: catalogText(de, "writing.workspace.proposals.generate"),
      }),
    );
    await waitFor(() =>
      expect(onRewrite).toHaveBeenCalledWith({
        passage: "Ein Satz",
        tone: "poetic",
        instruction: "knapper formulieren",
      }),
    );
    await waitFor(() => expect(screen.queryByTestId("rewrite-popover")).toBeNull());
  });

  it("a no-change answer keeps the popover on its honest sentence", async () => {
    const onRewrite = vi.fn(async (): Promise<RewriteOutcome> => ({ kind: "no-change" }));
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    const editor = await mountRewrite("Ein Satz zum Umschreiben.", { onRewrite });
    act(() => {
      editor.commands.setTextSelection({ from: 1, to: 9 });
    });
    await user.click(screen.getByTestId("rewrite-door"));
    await user.click(
      within(screen.getByTestId("rewrite-popover")).getByRole("button", {
        name: catalogText(de, "writing.workspace.proposals.generate"),
      }),
    );
    const popover = await screen.findByTestId("rewrite-popover");
    expect(
      within(popover).getByText(catalogText(de, "writing.workspace.proposals.noChange")),
    ).toBeTruthy();
    await user.click(
      within(popover).getByRole("button", {
        name: catalogText(de, "writing.workspace.proposals.close"),
      }),
    );
    await waitFor(() => expect(screen.queryByTestId("rewrite-popover")).toBeNull());
  });

  it("the popover falls with its selection — no stale passage over a new one", async () => {
    const onRewrite = vi.fn(async (): Promise<RewriteOutcome> => ({ kind: "created" }));
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    const editor = await mountRewrite("Ein Satz zum Umschreiben.", { onRewrite });
    act(() => {
      editor.commands.setTextSelection({ from: 1, to: 9 });
    });
    await user.click(screen.getByTestId("rewrite-door"));
    expect(screen.getByTestId("rewrite-popover")).toBeTruthy();

    // The selection collapses: the popover dies with its anchor instead of
    // outliving it (and holding the ghost's capture down).
    act(() => {
      editor.commands.setTextSelection(1);
    });
    await waitFor(() => expect(screen.queryByTestId("rewrite-popover")).toBeNull());

    // A new selection reopens the door — closed, with nothing carried over.
    act(() => {
      editor.commands.setTextSelection({ from: 10, to: 18 });
    });
    const door = await screen.findByTestId("rewrite-door");
    expect(door.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByTestId("rewrite-popover")).toBeNull();

    // Generate over the NEW selection: the old passage never resurfaces.
    await user.click(door);
    const popover = await screen.findByTestId("rewrite-popover");
    await user.click(
      within(popover).getByRole("button", {
        name: catalogText(de, "writing.workspace.proposals.generate"),
      }),
    );
    await waitFor(() =>
      expect(onRewrite).toHaveBeenCalledWith({
        passage: "zum Umsc",
        tone: "neutral",
        instruction: null,
      }),
    );
  });

  it("Escape closes the popover and the caret lands back in the prose", async () => {
    const onRewrite = vi.fn(async (): Promise<RewriteOutcome> => ({ kind: "created" }));
    const editor = await mountRewrite("Ein Satz zum Umschreiben.", { onRewrite });
    act(() => {
      editor.commands.setTextSelection({ from: 1, to: 9 });
    });
    fireEvent.click(screen.getByTestId("rewrite-door"));
    const field = screen.getByTestId("rewrite-instruction");
    fireEvent.keyDown(field, { key: "Escape" });
    await waitFor(() => expect(screen.queryByTestId("rewrite-popover")).toBeNull());
    await waitFor(() => expect(editor.view.hasFocus()).toBe(true));
    expect(onRewrite).not.toHaveBeenCalled();
  });

  it("an error answer keeps the popover open on its sentence", async () => {
    const onRewrite = vi.fn(
      async (): Promise<RewriteOutcome> => ({
        kind: "error",
        messageKey: "writing.workspace.proposals.errorSelection",
      }),
    );
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    const editor = await mountRewrite("Ein Satz zum Umschreiben.", { onRewrite });
    act(() => {
      editor.commands.setTextSelection({ from: 1, to: 9 });
    });
    await user.click(screen.getByTestId("rewrite-door"));
    const popover = await screen.findByTestId("rewrite-popover");
    await user.click(
      within(popover).getByRole("button", {
        name: catalogText(de, "writing.workspace.proposals.generate"),
      }),
    );
    expect(
      await screen.findByText(catalogText(de, "writing.workspace.proposals.errorSelection")),
    ).toBeTruthy();
    // Still open, still worded — the writer fixes and retries in place.
    expect(screen.getByTestId("rewrite-popover")).toBeTruthy();
    expect(screen.getByTestId("rewrite-tone-neutral")).toBeTruthy();
  });

  it("a mark-shared selection opens the refusal face at the door — nothing sent (2.2 H2)", async () => {
    const onRewrite = vi.fn(async (): Promise<RewriteOutcome> => ({ kind: "created" }));
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    const editor = await mountRewrite("**fett** und klar.", { onRewrite });
    // Inside the bold run: serializing the fragment would invent the
    // delimiters around "et" — the door refuses client-side instead.
    act(() => {
      editor.commands.setTextSelection({ from: 2, to: 4 });
    });
    await user.click(screen.getByTestId("rewrite-door"));
    const popover = await screen.findByTestId("rewrite-popover");
    expect(
      within(popover).getByText(catalogText(de, "writing.workspace.proposals.errorMarkCut")),
    ).toBeTruthy();
    expect(
      within(popover).queryByRole("button", {
        name: catalogText(de, "writing.workspace.proposals.generate"),
      }),
    ).toBeNull();
    expect(onRewrite).not.toHaveBeenCalled();
  });

  it("a word cut from a longer marked run refuses even when the fragment exists elsewhere (H2a/H2b)", async () => {
    const onRewrite = vi.fn(async (): Promise<RewriteOutcome> => ({ kind: "created" }));
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    // (a) "red" cut from "**red fox**" while "**red**" stands later in the
    // body: the invented-delimiter passage "**red**" would resolve at the
    // wrong place — refused at the door, nothing sent.
    const a = await mountRewrite("**red fox** und **red**.", { onRewrite });
    act(() => {
      a.commands.setTextSelection({ from: 1, to: 4 });
    });
    await user.click(screen.getByTestId("rewrite-door"));
    const popoverA = await screen.findByTestId("rewrite-popover");
    expect(
      within(popoverA).getByText(catalogText(de, "writing.workspace.proposals.errorMarkCut")),
    ).toBeTruthy();
    expect(onRewrite).not.toHaveBeenCalled();
    cleanup();

    // (b) "win" cut from "**winter**" with "**win**" later in the body.
    const b = await mountRewrite("**winter** kam. **win** stand.", { onRewrite });
    act(() => {
      b.commands.setTextSelection({ from: 1, to: 4 });
    });
    await user.click(screen.getByTestId("rewrite-door"));
    const popoverB = await screen.findByTestId("rewrite-popover");
    expect(
      within(popoverB).getByText(catalogText(de, "writing.workspace.proposals.errorMarkCut")),
    ).toBeTruthy();
    expect(onRewrite).not.toHaveBeenCalled();
  });

  it("the whole marked run is allowed and passes byte-exact (H2c); plain cuts pass untouched (H2d)", async () => {
    const onRewrite = vi.fn(async (_request: RewriteRequest): Promise<RewriteOutcome> => ({
      kind: "created",
    }));
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    const editor = await mountRewrite("**red** und mehr.", { onRewrite });
    act(() => {
      editor.commands.setTextSelection({ from: 1, to: 4 });
    });
    await user.click(screen.getByTestId("rewrite-door"));
    const popover = await screen.findByTestId("rewrite-popover");
    await user.click(
      within(popover).getByRole("button", {
        name: catalogText(de, "writing.workspace.proposals.generate"),
      }),
    );
    await waitFor(() =>
      expect(onRewrite).toHaveBeenCalledWith({
        passage: "**red**",
        tone: "neutral",
        instruction: null,
      }),
    );
    cleanup();

    const plain = await mountRewrite("winter ist kalt.", { onRewrite });
    act(() => {
      plain.commands.setTextSelection({ from: 1, to: 4 });
    });
    await user.click(screen.getByTestId("rewrite-door"));
    const plainPopover = await screen.findByTestId("rewrite-popover");
    await user.click(
      within(plainPopover).getByRole("button", {
        name: catalogText(de, "writing.workspace.proposals.generate"),
      }),
    );
    await waitFor(() =>
      expect(onRewrite).toHaveBeenCalledWith({
        passage: "win",
        tone: "neutral",
        instruction: null,
      }),
    );
  });
  it("a whole multi-block selection (list included) passes as one canonical passage", async () => {
    const onRewrite = vi.fn(async (_request: RewriteRequest): Promise<RewriteOutcome> => ({
      kind: "created",
    }));
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    const body = "Intro.\n\n- eins\n- zwei\n\nOutro.";
    const editor = await mountRewrite(body, { onRewrite });
    act(() => {
      editor.commands.selectAll();
    });
    await user.click(screen.getByTestId("rewrite-door"));
    const popover = await screen.findByTestId("rewrite-popover");
    await user.click(
      within(popover).getByRole("button", {
        name: catalogText(de, "writing.workspace.proposals.generate"),
      }),
    );
    await waitFor(() =>
      expect(onRewrite).toHaveBeenCalledWith({ passage: body, tone: "neutral", instruction: null }),
    );
  });

  it("a selection cut inside one list item opens the honest refusal face — no generate, nothing sent", async () => {
    const onRewrite = vi.fn(async (): Promise<RewriteOutcome> => ({ kind: "created" }));
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    const editor = await mountRewrite("Intro.\n\n- eins\n- zwei\n\nOutro.", { onRewrite });
    const inside = textPosition(editor, "zwei");
    act(() => {
      editor.commands.setTextSelection({ from: inside, to: inside + 2 });
    });
    await user.click(screen.getByTestId("rewrite-door"));
    // Not a silent door: the popover stands on the selection sentence,
    // with no Generate to send a passage the serializer cannot spell.
    const popover = await screen.findByTestId("rewrite-popover");
    expect(
      within(popover).getByText(catalogText(de, "writing.workspace.proposals.errorSelection")),
    ).toBeTruthy();
    expect(
      within(popover).queryByRole("button", {
        name: catalogText(de, "writing.workspace.proposals.generate"),
      }),
    ).toBeNull();
    expect(onRewrite).not.toHaveBeenCalled();
  });});

describe("the rewrite popover's seat — flip geometry (2.2 fix)", () => {
  it("seats below the selection's last line while the whole face fits", () => {
    const top = rewritePopoverTop({
      anchorTop: 100,
      anchorBottom: 120,
      barHeight: 36,
      popoverHeight: 200,
      viewportHeight: 800,
    });
    expect(top).toBe(120 + BAR_GAP + 10);
  });

  it("tips fully above the bar near the bottom edge — bar buttons uncovered", () => {
    const args = {
      anchorTop: 300,
      anchorBottom: 320,
      barHeight: 36,
      popoverHeight: 200,
      viewportHeight: 400,
    };
    const top = rewritePopoverTop(args);
    const barTop = args.anchorTop - BAR_GAP - args.barHeight;
    // The popover's bottom edge ends a full gap above the bar's top edge:
    // seated at z-40 over the bar's z-30, it never covers a bar button.
    expect(top + args.popoverHeight).toBe(barTop - 10);
    expect(top + args.popoverHeight).toBeLessThan(barTop);
  });

  it("neither seat fits: clamps at the 8px viewport margin instead of going negative", () => {
    const top = rewritePopoverTop({
      anchorTop: 120,
      anchorBottom: 550,
      barHeight: 36,
      popoverHeight: 240,
      viewportHeight: 600,
    });
    expect(top).toBeGreaterThanOrEqual(8);
    expect(top).toBe(8);
  });
});