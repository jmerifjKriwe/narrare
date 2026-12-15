/**
 * The tree row's quick menu (W4 Task 13) — the shelf quick menu's popover
 * discipline re-owned for the explorer's rows. The workspace drafts draw
 * no rename/delete affordance on the tree, so the established pattern
 * applies (the brief's rule: no invented geometry): the „···" trigger
 * (`more_vert`, the shelf's own face at the row's scale) opens a labelled
 * non-modal dialog with the eyebrow and the rows — edit/rename, the scene's
 * split command when the row offers one, and delete.
 * The actions hand off to the page's dialogs and close the menu; the
 * trigger's id rides along as the opener, so the dialog's close can return
 * focus to the row that asked.
 *
 * The popover portals to the body and docks under the trigger (fixed,
 * measured — the chapter card clips its overflow and the explorer body
 * scrolls, so an absolute child would be cut or drift): clamped into the
 * viewport, flipped above the trigger near the bottom edge, re-measured on
 * resize and scroll. Opening moves focus to the first row; Escape returns
 * to the trigger; an outside press closes without stealing focus. There is
 * no busy state here — the menu never runs a write itself. The open state
 * is reported to the page (#1012): the menu is one more portaled dialog
 * that owns the keyboard, so the continuation ghost yields its Esc to it.
 *
 * The trigger keeps the draft's calm: invisible at rest on an inactive
 * row, revealed on hover or keyboard focus (`group-focus-within`), always
 * visible while its menu stands. A control that cannot be seen until it is
 * wanted, but never hidden from the keyboard.
 */

import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { useTranslation } from "@shell/lib/i18n";
import { Icon } from "@shell/ui/icons";
import { FOCUS } from "@shell/ui/card";
import { menuWalkIndex } from "@shell/ui/menu";

/** The popover's width — the shelf menu's w-64 narrowed to the column. */
const PANEL_WIDTH = 192;

export function TreeMenu({
  label,
  editLabel,
  onEdit,
  onSplit,
  onDelete,
  onOpenChange,
}: {
  /** The eyebrow and the trigger's accessible name (chapter/scene options). */
  label: string;
  /** The first row's label — Umbenennen for a chapter, Bearbeiten for a scene. */
  editLabel: string;
  /** Hands off to the page's edit dialog; the argument is the trigger's id
   *  (the dialog's focus return). */
  onEdit: (openerId: string) => void;
  /** The scene-only split command (the scene-prose/2 change): the page
   *  selects the row first when it is inactive, then opens the panel. A
   *  chapter menu carries no split — a chapter is not a scene. */
  onSplit?: () => void;
  /** Hands off to the page's delete confirm, the same carry. */
  onDelete: (openerId: string) => void;
  /** Reports the menu's open state to the page (#1012): the menu is a
   *  portaled dialog that owns the keyboard, so the ghost must yield to
   *  it. The page keeps the open set in its overlay state. */
  onOpenChange?: (open: boolean) => void;
}) {
  const t = useTranslation();
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null);
  const triggerId = useId();
  const panelId = useId();
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const panelRef = useRef<HTMLDivElement | null>(null);
  const firstRowRef = useRef<HTMLButtonElement | null>(null);
  const onOpenChangeRef = useRef(onOpenChange);
  onOpenChangeRef.current = onOpenChange;

  // The page's overlay registry reads the live open state. The unmount
  // reports closed, so a tree swap with an open portal cannot leave the
  // page thinking a menu still owns the keyboard.
  useEffect(() => {
    onOpenChangeRef.current?.(open);
  }, [open]);
  useEffect(() => {
    return () => onOpenChangeRef.current?.(false);
  }, []);

  // Dock the panel under the trigger, clamped into the viewport and flipped
  // above near the bottom edge. Measured before paint; re-measured on
  // resize and on any scroll (the explorer body scrolls under the panel).
  useLayoutEffect(() => {
    if (!open) return;
    const compute = () => {
      const rect = triggerRef.current?.getBoundingClientRect();
      if (!rect) return;
      const margin = 8;
      const height = panelRef.current?.offsetHeight ?? 120;
      const left = Math.max(
        margin,
        Math.min(rect.right - PANEL_WIDTH, window.innerWidth - PANEL_WIDTH - margin),
      );
      const below = rect.bottom + 4;
      const top =
        below + height > window.innerHeight - margin
          ? Math.max(margin, rect.top - height - 4)
          : below;
      setPos({ top, left });
    };
    compute();
    window.addEventListener("resize", compute);
    window.addEventListener("scroll", compute, true);
    return () => {
      window.removeEventListener("resize", compute);
      window.removeEventListener("scroll", compute, true);
    };
  }, [open]);

  // Opening lands focus on the first row; Escape returns to the trigger,
  // an outside press closes without stealing focus (the shelf's discipline).
  useEffect(() => {
    if (!open) return;
    firstRowRef.current?.focus();
    function onKey(event: KeyboardEvent) {
      // The shared menu walk (Task 6): Arrow keys cycle the rows with
      // wrap, Home/End jump — the primitive Menu's walk, ported onto
      // this portaled popover (its measured dock-and-flip positioning
      // is the bespoke part the primitive does not carry).
      if (
        event.key === "ArrowDown" ||
        event.key === "ArrowUp" ||
        event.key === "Home" ||
        event.key === "End"
      ) {
        // The walk only owns keys while focus stands inside the panel:
        // tabbing out must not let a stray Home/End/arrow yank focus back.
        if (!panelRef.current?.contains(document.activeElement)) return;
        const rows = Array.from(
          panelRef.current?.querySelectorAll<HTMLButtonElement>("button:not([disabled])") ?? [],
        );
        if (rows.length === 0) return;
        event.preventDefault();
        const current = rows.findIndex((row) => row === document.activeElement);
        const target = menuWalkIndex(rows.length, current, event.key);
        rows[target]?.focus();
        return;
      }
      if (event.key !== "Escape") return;
      event.preventDefault();
      setOpen(false);
      triggerRef.current?.focus();
    }
    function onDown(event: MouseEvent) {
      const target = event.target as Node;
      if (panelRef.current?.contains(target) || triggerRef.current?.contains(target)) return;
      setOpen(false);
    }
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onDown);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onDown);
    };
  }, [open]);

  function handoff(action: (openerId: string) => void) {
    setOpen(false);
    action(triggerId);
  }

  return (
    <>
      <button
        type="button"
        id={triggerId}
        ref={triggerRef}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        aria-label={label}
        onClick={() => setOpen((previous) => !previous)}
        className={`flex h-6 min-w-6 shrink-0 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:text-foreground ${FOCUS} ${
          open ? "opacity-100" : "opacity-0 group-hover:opacity-100 group-focus-within:opacity-100"
        }`}
      >
        <Icon name="moreVert" size={14} />
      </button>
      {open &&
        createPortal(
          <div
            id={panelId}
            ref={panelRef}
            role="dialog"
            aria-label={label}
            style={{ position: "fixed", top: pos?.top ?? 0, left: pos?.left ?? 0, width: PANEL_WIDTH }}
            className="z-50 rounded-[var(--radius-surface)] border border-outline-variant bg-surface-container-lowest p-1.5 shadow-overlay"
          >
            <div className="mb-1 border-b border-rule px-2.5 py-1 text-eyebrow font-semibold uppercase tracking-wider text-muted">
              {label}
            </div>
            <button
              type="button"
              ref={firstRowRef}
              onClick={() => handoff(onEdit)}
              className={`flex w-full items-center gap-2.5 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-left text-label text-foreground transition-colors hover:bg-surface-container ${FOCUS}`}
            >
              <span className="text-muted">
                <Icon name="write" size={16} />
              </span>
              {editLabel}
            </button>
            {onSplit !== undefined && (
              <button
                type="button"
                onClick={() => {
                  setOpen(false);
                  onSplit();
                }}
                className={`flex w-full items-center gap-2.5 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-left text-label text-foreground transition-colors hover:bg-surface-container ${FOCUS}`}
              >
                <span className="text-muted">
                  <Icon name="arrowRight" size={16} />
                </span>
                {t("writing.workspace.tree.splitScene")}
              </button>
            )}
            <button
              type="button"
              onClick={() => handoff(onDelete)}
              className={`flex w-full items-center gap-2.5 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-left text-label text-danger transition-colors hover:bg-danger/10 ${FOCUS}`}
            >
              <span>
                <Icon name="trash" size={16} />
              </span>
              {t("writing.workspace.tree.delete")}
            </button>
          </div>,
          document.body,
        )}
    </>
  );
}
