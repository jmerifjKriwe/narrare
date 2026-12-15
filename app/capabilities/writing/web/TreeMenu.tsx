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
 * The popover renders through the shared Menu in its portal form (Task 9):
 * docked under the trigger (fixed, measured — the chapter card clips its
 * overflow and the explorer body scrolls, so an absolute child would be
 * cut or drift), clamped into the viewport, flipped above the trigger
 * near the bottom edge, re-measured on resize and scroll. Opening moves
 * focus to the first row; Escape returns to the trigger; an outside press
 * closes without stealing focus. There is no busy state here — the menu
 * never runs a write itself. The open state is reported to the page
 * (#1012): the menu is one more portaled dialog that owns the keyboard,
 * so the continuation ghost yields its Esc to it. The report stays in
 * this wrapper (the shared Menu has no unmount report): mount, every
 * transition and unmount all report through the page's callback here.
 *
 * The trigger keeps the draft's calm: invisible at rest on an inactive
 * row, revealed on hover or keyboard focus (`group-focus-within`), always
 * visible while its menu stands. A control that cannot be seen until it is
 * wanted, but never hidden from the keyboard.
 */

import { useEffect, useId, useRef, useState } from "react";

import { useTranslation } from "@shell/lib/i18n";
import { Icon } from "@shell/ui/icons";
import { FOCUS } from "@shell/ui/card";
import { Menu, type MenuEntry } from "@shell/ui/menu";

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
  const triggerId = useId();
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

  const rowFace = `flex w-full items-center gap-2.5 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-left text-label text-foreground transition-colors hover:bg-surface-container ${FOCUS}`;

  const items: MenuEntry[] = [
    { type: "header", key: "eyebrow", content: label },
    {
      key: "edit",
      label: (
        <span className="flex items-center gap-2.5">
          <span className="text-muted">
            <Icon name="write" size={16} />
          </span>
          {editLabel}
        </span>
      ),
      onSelect: () => onEdit(triggerId),
    },
    ...(onSplit !== undefined
      ? [
          {
            key: "split",
            label: (
              <span className="flex items-center gap-2.5">
                <span className="text-muted">
                  <Icon name="arrowRight" size={16} />
                </span>
                {t("writing.workspace.tree.splitScene")}
              </span>
            ),
            onSelect: () => onSplit(),
          } satisfies MenuEntry,
        ]
      : []),
    {
      key: "delete",
      label: (
        <span className="flex items-center gap-2.5">
          <span>
            <Icon name="trash" size={16} />
          </span>
          {t("writing.workspace.tree.delete")}
        </span>
      ),
      onSelect: () => onDelete(triggerId),
    },
  ];

  return (
    <Menu
      role="dialog"
      portal
      align="end"
      label={label}
      triggerLabel={label}
      triggerId={triggerId}
      triggerContent={<Icon name="moreVert" size={14} />}
      showTriggerIndicator={false}
      triggerClassName={({ open: menuOpen }) =>
        `flex h-6 min-w-6 shrink-0 items-center justify-center rounded-[var(--radius-sm)] text-muted transition-colors hover:text-foreground ${FOCUS} ${
          menuOpen ? "opacity-100" : "opacity-0 group-hover:opacity-100 group-focus-within:opacity-100"
        }`
      }
      panelClassName="z-50 rounded-[var(--radius-surface)] border border-outline-variant bg-surface-container-lowest p-1.5 shadow-overlay"
      panelStyle={{ width: PANEL_WIDTH }}
      wrapperClassName="contents"
      headerEntryClassName="mb-1 border-b border-rule px-2.5 py-1 text-eyebrow font-semibold uppercase tracking-wider text-muted"
      itemClassName={({ key }) =>
        key === "delete"
          ? `flex w-full items-center gap-2.5 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-left text-label text-danger transition-colors hover:bg-danger/10 ${FOCUS}`
          : rowFace
      }
      open={open}
      onOpenChange={setOpen}
      items={items}
    />
  );
}
