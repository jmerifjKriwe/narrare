import { Fragment, useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { createPortal } from "react-dom";

import { FOCUS } from "./card";
import { Icon } from "./icons";
import { Spinner } from "./spinner";

/**
 * The shared Menu (Task 4, D6): the keyboard walk copied from TopBar and
 * IconRail stands one last time, here — trigger arrows open, item arrows
 * walk with wrap over the enabled rows, Home/End jump, Enter/Space
 * choose, Escape closes back onto the trigger, Tab closes onto the
 * trigger and walks on, an outside press only closes. Opening focuses
 * the first enabled row.
 *
 * Issue #1397 extensions: `role="dialog"` keeps the menu/dialog semantics
 * of TreeMenu/ShelfQuickMenu beside the same walk; `portal` docks the
 * panel to the body (`below` with flip, `right` beside the trigger);
 * entries gain `busy` (disabled + `aria-busy` + spinner, out of the
 * walk), `checked` (radio semantics + indicator), `expanded` (the
 * disclosure state of an expander row, `aria-expanded`), `refCb` (the
 * caller's row handle) and `confirm` (the staged confirm stage);
 * `content` entries render bare. Face slots (`triggerClassName`, `panelClassName`,
 * `itemClassName`, `wrapperClassName`, `separatorClassName`,
 * `headerEntryClassName`, `metaClassName`, the four stage-chrome slots)
 * REPLACE their default strings so a migrated bespoke face stays
 * class-identical: a function result is the whole string, a plain
 * string replaces the base and the primitive still appends its
 * disabled suffix. `open`/`stagedConfirmKey` may be controlled; every
 * transition is reported through the callbacks.
 */
export type MenuEntry =
  | {
      type?: "item";
      key: string;
      label: ReactNode;
      meta?: ReactNode;
      active?: boolean;
      disabled?: boolean;
      /** The write is running on this row: disabled, `aria-busy`, the
       *  shared spinner leads, and the row leaves the walk. The label
       *  swaps to `busyLabel` while busy when one is given. */
      busy?: boolean;
      busyLabel?: ReactNode;
      /** Radio state: `menuitemradio` + `aria-checked` + the check
       *  indicator (the Menu's `checkedIndicator`, else the 14px check). */
      checked?: boolean;
      /** Disclosure state: the row opens a nested list under itself
       *  (ShelfQuickMenu's Export formats). Rendered as `aria-expanded`
       *  on the row when given — `true`/`false` both announce; on every
       *  other row the attribute stays absent. */
      expanded?: boolean;
      /** The caller's handle on the row node (focus-restore, etc.). An
       *  inline `refCb` is called with `null` then the node on every
       *  re-render (React callback-ref semantics). */
      refCb?: (node: HTMLButtonElement | null) => void;
      /** Staged confirm: selecting the row opens this stage instead of
       *  closing. While `busy`, the stage holds with both doors disabled
       *  and Escape, outside press and the trigger toggle are all ignored,
       *  until the caller settles it through the controlled props. The
       *  stage doors are plain buttons, not menuitems: under
       *  `role="menu"` the panel keeps menu semantics while staged (the
       *  shipped consumer renders `role="dialog"`). */
      confirm?: {
        title: ReactNode;
        body?: ReactNode;
        confirmLabel: ReactNode;
        /** Required: no default label may live in `web/ui`. */
        cancelLabel: ReactNode;
        onConfirm: () => void;
        /** Default true; a busy stage is caller-owned (`false` here and
         *  close through the controlled props when the write settles). */
        closeOnConfirm?: boolean;
        initialFocus?: "confirm" | "cancel";
        busy?: boolean;
        busyLabel?: ReactNode;
        icon?: ReactNode;
      };
      onSelect?: () => void;
      /** Selecting this row runs `onSelect` and keeps the menu open with
       *  focus on the row (ShelfQuickMenu's Export). Default select closes
       *  back onto the trigger — unless `closeDisabled` holds the menu,
       *  in which case the select still fires and the menu stays open. */
      keepOpenOnSelect?: boolean;
    }
  | { type: "separator"; key: string }
  | { type: "header"; key: string; content: ReactNode }
  | { type: "content"; key: string; content: ReactNode };

/** The shared walk's next row index: ArrowDown/ArrowUp cycle with wrap,
 * Home/End jump. `current` is the focused row's index, or -1 when focus
 * stands outside the rows (ArrowDown then lands on the first). */
export function menuWalkIndex(length: number, current: number, key: string): number {
  if (key === "Home") return 0;
  if (key === "End") return length - 1;
  if (key === "ArrowDown") return (current + 1) % length;
  return current <= 0 ? length - 1 : current - 1;
}

const DEFAULT_TRIGGER_CLASS = `flex items-center gap-2 rounded-[var(--radius-control)] border border-border bg-surface-container-low px-2.5 py-1.5 text-meta font-medium text-foreground transition-colors hover:border-outline-variant ${FOCUS}`;
const DEFAULT_PANEL_CLASS =
  "absolute top-full z-50 mt-1.5 min-w-56 rounded-[var(--radius-control)] border border-border bg-surface-container-lowest p-1 shadow-overlay";
const DEFAULT_PORTAL_PANEL_CLASS =
  "z-50 min-w-56 rounded-[var(--radius-control)] border border-border bg-surface-container-lowest p-1 shadow-overlay";
const DEFAULT_SEPARATOR_CLASS = "my-1 border-t border-rule";
const DEFAULT_HEADER_ENTRY_CLASS = "border-b border-rule px-3 py-2";
const DEFAULT_META_CLASS = "text-muted";
const DEFAULT_STAGE_CLASS = "flex items-start gap-2.5";
const DEFAULT_STAGE_DOORS_CLASS = "mt-3 flex items-center justify-end gap-2 border-t border-rule pt-2";
const DEFAULT_CANCEL_DOOR_CLASS = `rounded-[var(--radius-sm)] border border-border px-2.5 py-1.5 text-meta text-muted transition-colors hover:bg-surface-container-low disabled:cursor-not-allowed disabled:opacity-50 ${FOCUS}`;
const DEFAULT_CONFIRM_DOOR_CLASS = `inline-flex items-center gap-1.5 rounded-[var(--radius-sm)] border border-primary/20 bg-surface-container-low px-3 py-1.5 text-meta font-semibold text-primary transition-colors hover:bg-secondary-container disabled:cursor-not-allowed disabled:opacity-50 ${FOCUS}`;
const DISABLED_SUFFIX = "cursor-not-allowed opacity-50";

export function Menu({
  label,
  triggerLabel,
  triggerContent,
  triggerClassName,
  items,
  align = "start",
  className,
  role = "menu",
  portal = false,
  portalPlacement = "below",
  closeDisabled = false,
  triggerDisabled = false,
  triggerId,
  triggerTitle,
  showTriggerIndicator = true,
  checkedIndicator,
  panelClassName,
  itemClassName,
  wrapperClassName,
  separatorClassName,
  headerEntryClassName,
  metaClassName,
  stageClassName,
  stageDoorsClassName,
  confirmClassName,
  cancelClassName,
  portalGap = 4,
  panelStyle,
  open: openProp,
  onOpenChange,
  stagedConfirmKey: stagedConfirmKeyProp,
  onStagedConfirmKeyChange,
}: {
  label: string;
  triggerLabel: string;
  triggerContent: ReactNode;
  triggerClassName?: string | ((s: { open: boolean }) => string);
  items: readonly MenuEntry[];
  align?: "start" | "end";
  /** Legacy append to the default panel string; ignored when
   *  `panelClassName` replaces the panel wholesale. */
  className?: string;
  /** `"menu"` (default) or `"dialog"`: the trigger's `aria-haspopup`
   *  mirrors it and item rows carry `menuitem` roles only under `"menu"`. */
  role?: "menu" | "dialog";
  /** Render the panel into the body, `position: fixed`, measured. */
  portal?: boolean;
  portalPlacement?: "below" | "right";
  /** Hold the menu against Escape, outside press, Tab from a row and
   *  the trigger toggle; item select still fires but does not close. */
  closeDisabled?: boolean;
  /** The trigger ignores activation and says so (`aria-disabled`), but
   *  stays focusable (no real `disabled`). */
  triggerDisabled?: boolean;
  triggerId?: string;
  triggerTitle?: string;
  showTriggerIndicator?: boolean;
  /** Checked rows' indicator node; default the 14px check glyph. */
  checkedIndicator?: ReactNode;
  /** REPLACES the panel string; switches with the caller's stage state.
   *  When given, the legacy `className` append and `align`'s class
   *  positioning are ignored (portal mode: `align` still anchors). */
  panelClassName?: string;
  itemClassName?:
    | string
    | ((s: { key: string; index: number; active?: boolean; checked?: boolean; busy?: boolean; disabled?: boolean }) => string);
  /** REPLACES the wrapper string. */
  wrapperClassName?: string;
  /** REPLACES the separator string. */
  separatorClassName?: string;
  /** REPLACES the header-entry wrapper string. */
  headerEntryClassName?: string;
  /** REPLACES the meta span string. */
  metaClassName?: string;
  /** REPLACES the stage container string. */
  stageClassName?: string;
  /** REPLACES the stage doors row string. */
  stageDoorsClassName?: string;
  /** Door slots: a function result is the whole string and receives the
   *  busy state; a plain string renders as-is (no busy tail is appended). */
  confirmClassName?: string | ((s: { busy: boolean }) => string);
  cancelClassName?: string | ((s: { busy: boolean }) => string);
  /** Portal offset from the trigger edge, in px. */
  portalGap?: number;
  /** Applied to the panel. Portal mode: the computed left/top win, other
   *  caller properties (a fixed width) apply. */
  panelStyle?: CSSProperties;
  /** Controlled open state; caller state wins when defined. */
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  /** Controlled staged-confirm key; caller state wins when defined. */
  stagedConfirmKey?: string | null;
  onStagedConfirmKeyChange?: (key: string | null) => void;
}) {
  const [internalOpen, setInternalOpen] = useState(false);
  const [internalStagedKey, setInternalStagedKey] = useState<string | null>(null);
  const wrapperRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const panelRef = useRef<HTMLDivElement | null>(null);
  const itemRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const confirmDoorRef = useRef<HTMLButtonElement | null>(null);
  const cancelDoorRef = useRef<HTMLButtonElement | null>(null);
  const pendingReturnIndexRef = useRef<number | null>(null);
  const focusedRowIndexRef = useRef<number | null>(null);
  const prevOpenForStageResetRef = useRef(false);
  const prevOpenRef = useRef(false);
  const prevStageKeyRef = useRef<string | null>(null);
  const menuId = useId().replace(/:/g, "");

  const controlledOpen = openProp !== undefined;
  const controlledStage = stagedConfirmKeyProp !== undefined;
  const open = controlledOpen ? openProp : internalOpen;
  const effectiveStageKey = controlledStage ? stagedConfirmKeyProp : internalStagedKey;

  const enabled = items.flatMap((entry, index) =>
    (entry.type === undefined || entry.type === "item") && !entry.disabled && !entry.busy ? [index] : [],
  );
  const firstEnabled = enabled[0];

  let stageEntry: Extract<MenuEntry, { type?: "item" }> | undefined;
  let stageIndex = -1;
  if (effectiveStageKey !== null) {
    items.forEach((entry, index) => {
      if (
        stageEntry === undefined &&
        (entry.type === undefined || entry.type === "item") &&
        entry.key === effectiveStageKey &&
        entry.confirm !== undefined
      ) {
        stageEntry = entry;
        stageIndex = index;
      }
    });
  }
  const stageKeyNow = stageEntry?.key ?? null;
  const stageBusy = stageEntry?.confirm?.busy ?? false;

  const requestOpen = useCallback(
    (next: boolean) => {
      if (next === open) return;
      if (!controlledOpen) setInternalOpen(next);
      onOpenChange?.(next);
    },
    [open, controlledOpen, onOpenChange],
  );

  const requestStage = useCallback(
    (next: string | null) => {
      if (next === effectiveStageKey) return;
      if (!controlledStage) setInternalStagedKey(next);
      onStagedConfirmKeyChange?.(next);
    },
    [effectiveStageKey, controlledStage, onStagedConfirmKeyChange],
  );

  const closeMenu = useCallback(
    (returnFocus: boolean) => {
      requestOpen(false);
      requestStage(null);
      if (returnFocus) triggerRef.current?.focus({ preventScroll: true });
    },
    [requestOpen, requestStage],
  );

  const returnToList = useCallback(() => {
    if (stageIndex >= 0) pendingReturnIndexRef.current = stageIndex;
    requestStage(null);
  }, [stageIndex, requestStage]);

  function select(entry: Extract<MenuEntry, { type?: "item" }>) {
    if (entry.confirm !== undefined) {
      requestStage(entry.key);
      return;
    }
    entry.onSelect?.();
    if (entry.keepOpenOnSelect || closeDisabled) return;
    closeMenu(true);
  }

  const focusStageDoor = useCallback((entry: Extract<MenuEntry, { type?: "item" }>) => {
    const target =
      entry.confirm?.initialFocus === "cancel" ? cancelDoorRef.current : confirmDoorRef.current;
    target?.focus({ preventScroll: true });
  }, []);

  // Focus lands on transitions only: opening (first enabled row, or the
  // stage door when the panel opens at a stage), entering a stage (its
  // door), and returning from a stage (the originating row). A re-render
  // while open never steals focus back.
  useEffect(() => {
    if (open) {
      if (!prevOpenRef.current) {
        if (stageEntry !== undefined) focusStageDoor(stageEntry);
        else if (firstEnabled !== undefined) itemRefs.current[firstEnabled]?.focus({ preventScroll: true });
      } else if (stageKeyNow !== prevStageKeyRef.current) {
        if (stageEntry !== undefined) {
          focusStageDoor(stageEntry);
        } else if (prevStageKeyRef.current !== null) {
          const pending = pendingReturnIndexRef.current;
          pendingReturnIndexRef.current = null;
          const pendingNode = pending !== null ? itemRefs.current[pending] : null;
          if (pending !== null && pendingNode && !pendingNode.disabled) {
            pendingNode.focus({ preventScroll: true });
          } else if (pending !== null) {
            // The originating row became disabled/busy (or left the list)
            // while the stage stood: never focus a disabled row — the
            // focus-loss rule's fallback is the trigger.
            triggerRef.current?.focus({ preventScroll: true });
          } else if (firstEnabled !== undefined) {
            itemRefs.current[firstEnabled]?.focus({ preventScroll: true });
          }
        }
      }
    }
    prevOpenRef.current = open;
    prevStageKeyRef.current = stageKeyNow;
  }, [open, stageEntry, stageKeyNow, firstEnabled, focusStageDoor]);

  // Focus-loss rule: the focused row becoming disabled or busy after an
  // items change strands focus on the body (the browser blurs a disabled
  // row) — move it to the trigger instead. The trigger stays focusable
  // even when `triggerDisabled` only sets `aria-disabled`.
  useEffect(() => {
    if (!open || stageEntry !== undefined) return;
    const at = focusedRowIndexRef.current;
    if (at === null) return;
    const entry = items[at];
    if (entry === undefined || (entry.type !== undefined && entry.type !== "item")) return;
    if (!entry.disabled && !entry.busy) return;
    const active = document.activeElement;
    if (active === document.body || active === itemRefs.current[at]) {
      triggerRef.current?.focus({ preventScroll: true });
      focusedRowIndexRef.current = null;
    }
  }, [items, open, stageEntry]);

  // Stale-stage reset: when a controlled `open` turns false, an
  // uncontrolled stage must not survive into the next open (which would
  // land on the stage instead of the list). The controlled-stage path
  // (a defined `stagedConfirmKey` prop) is the caller's state, untouched.
  useEffect(() => {
    const wasOpen = prevOpenForStageResetRef.current;
    prevOpenForStageResetRef.current = open;
    if (wasOpen && !open && !controlledStage && internalStagedKey !== null) {
      setInternalStagedKey(null);
      onStagedConfirmKeyChange?.(null);
    }
  }, [open, controlledStage, internalStagedKey, onStagedConfirmKeyChange]);

  useEffect(() => {
    if (!open) return;
    function onKey(event: KeyboardEvent) {
      if (event.key !== "Escape" || closeDisabled) return;
      if (stageEntry !== undefined) {
        if (stageBusy) return;
        event.preventDefault();
        returnToList();
        return;
      }
      event.preventDefault();
      closeMenu(true);
    }
    function onDown(event: MouseEvent) {
      if (closeDisabled || stageBusy) return;
      const target = event.target as Node;
      if (wrapperRef.current?.contains(target)) return;
      if (panelRef.current?.contains(target)) return;
      closeMenu(false);
    }
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onDown);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onDown);
    };
  }, [open, closeDisabled, stageEntry, stageBusy, closeMenu, returnToList]);

  // Portal docking: measured from the trigger rect on open, re-measured
  // on resize/scroll and whenever a render changes the panel (the stage
  // switch changes its height). The guarded setState settles at once.
  const [portalPos, setPortalPos] = useState<{ left: number; top: number } | null>(null);
  const computePortalPos = useCallback(() => {
    const rect = triggerRef.current?.getBoundingClientRect();
    if (!rect) return;
    const panel = panelRef.current;
    const panelRect = panel?.getBoundingClientRect();
    const panelWidth = panelRect?.width || panel?.offsetWidth || 0;
    const panelHeight = panelRect?.height || panel?.offsetHeight || 0;
    let left: number;
    let top: number;
    if (portalPlacement === "right") {
      left = Math.max(8, Math.min(rect.right + portalGap, window.innerWidth - 8 - panelWidth));
      top = Math.max(8, Math.min(rect.top, window.innerHeight - 8 - panelHeight));
    } else {
      left = align === "end" ? rect.right - panelWidth : rect.left;
      const belowTop = rect.bottom + portalGap;
      top =
        belowTop + panelHeight > window.innerHeight - 8
          ? Math.max(8, rect.top - portalGap - panelHeight)
          : belowTop;
      left = Math.max(8, Math.min(left, window.innerWidth - 8 - panelWidth));
    }
    setPortalPos((previous) =>
      previous !== null && previous.left === left && previous.top === top ? previous : { left, top },
    );
  }, [portalPlacement, align, portalGap]);

  useLayoutEffect(() => {
    if (portal && open) computePortalPos();
  });

  useEffect(() => {
    if (!portal || !open) return;
    window.addEventListener("resize", computePortalPos);
    window.addEventListener("scroll", computePortalPos, true);
    return () => {
      window.removeEventListener("resize", computePortalPos);
      window.removeEventListener("scroll", computePortalPos, true);
    };
  }, [portal, open, computePortalPos]);

  // The stage doors walk between the two answers (ShelfQuickMenu's pinned
  // arrows): ArrowDown/ArrowUp wrap, Home/End jump. Tab has no handler
  // here — native behaviour, the menu and stage stay.
  function doorKey(event: React.KeyboardEvent<HTMLButtonElement>, at: number) {
    if (
      event.key !== "ArrowDown" &&
      event.key !== "ArrowUp" &&
      event.key !== "Home" &&
      event.key !== "End"
    )
      return;
    event.preventDefault();
    const doors = [cancelDoorRef.current, confirmDoorRef.current];
    const next = menuWalkIndex(doors.length, at, event.key);
    doors[next]?.focus({ preventScroll: true });
  }

  function triggerKey(event: React.KeyboardEvent<HTMLButtonElement>) {
    if (triggerDisabled) return;
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    requestOpen(true);
  }

  function itemKey(event: React.KeyboardEvent<HTMLButtonElement>, at: number) {
    let next: number | undefined;
    const position = enabled.indexOf(at);
    if (event.key === "ArrowDown") next = enabled[(position + 1) % enabled.length];
    else if (event.key === "ArrowUp") next = enabled[(position - 1 + enabled.length) % enabled.length];
    else if (event.key === "Home") next = enabled[0];
    else if (event.key === "End") next = enabled[enabled.length - 1];
    else if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      event.currentTarget.click();
      return;
    } else if (event.key === "Tab") {
      if (closeDisabled) {
        event.preventDefault();
        return;
      }
      closeMenu(true);
      return;
    } else return;
    event.preventDefault();
    if (next !== undefined) itemRefs.current[next]?.focus({ preventScroll: true });
  }

  const triggerClass =
    typeof triggerClassName === "function"
      ? triggerClassName({ open })
      : typeof triggerClassName === "string"
        ? triggerDisabled
          ? `${triggerClassName} ${DISABLED_SUFFIX}`
          : triggerClassName
        : triggerDisabled
          ? `${DEFAULT_TRIGGER_CLASS} ${DISABLED_SUFFIX}`
          : DEFAULT_TRIGGER_CLASS;

  const panelClass =
    panelClassName ??
    (portal
      ? `${DEFAULT_PORTAL_PANEL_CLASS}${className !== undefined ? ` ${className}` : ""}`
      : `${DEFAULT_PANEL_CLASS} ${align === "end" ? "right-0" : "left-0"}${className !== undefined ? ` ${className}` : ""}`);

  const panelStyleFinal: CSSProperties | undefined = portal
    ? { ...panelStyle, position: "fixed", left: portalPos?.left ?? 0, top: portalPos?.top ?? 0 }
    : panelStyle;

  function rowClass(
    entry: Extract<MenuEntry, { type?: "item" }>,
    index: number,
  ): string {
    if (typeof itemClassName === "function") {
      return itemClassName({
        key: entry.key,
        index,
        ...(entry.active !== undefined ? { active: entry.active } : {}),
        ...(entry.checked !== undefined ? { checked: entry.checked } : {}),
        ...(entry.busy !== undefined ? { busy: entry.busy } : {}),
        ...(entry.disabled !== undefined ? { disabled: entry.disabled } : {}),
      });
    }
    const suffix = entry.disabled || entry.busy ? ` ${DISABLED_SUFFIX}` : "";
    if (typeof itemClassName === "string") return `${itemClassName}${suffix}`;
    return `flex w-full items-center justify-between gap-2 rounded-[var(--radius-sm)] px-3 py-2 text-left text-meta transition-colors ${FOCUS} ${
      entry.active
        ? "bg-surface-container font-semibold text-primary"
        : "text-foreground hover:bg-surface-container"
    }${suffix}`;
  }

  function doorClass(
    prop: string | ((s: { busy: boolean }) => string) | undefined,
    fallback: string,
  ): string {
    if (typeof prop === "function") return prop({ busy: stageBusy });
    return prop ?? fallback;
  }

  const stageConfirm = stageEntry?.confirm;
  const stageNode =
    stageConfirm !== undefined ? (
      <>
        <div className={stageClassName ?? DEFAULT_STAGE_CLASS}>
          {stageConfirm.icon}
          <div>
            {stageConfirm.title}
            {stageConfirm.body}
          </div>
        </div>
        <div className={stageDoorsClassName ?? DEFAULT_STAGE_DOORS_CLASS}>
          <button
            type="button"
            ref={cancelDoorRef}
            disabled={stageBusy}
            onKeyDown={(event) => doorKey(event, 0)}
            onClick={() => {
              if (!stageBusy) returnToList();
            }}
            className={doorClass(cancelClassName, DEFAULT_CANCEL_DOOR_CLASS)}
          >
            {stageConfirm.cancelLabel}
          </button>
          <button
            type="button"
            ref={confirmDoorRef}
            disabled={stageBusy}
            onKeyDown={(event) => doorKey(event, 1)}
            onClick={() => {
              if (stageBusy) return;
              stageConfirm.onConfirm();
              if (stageConfirm.closeOnConfirm ?? true) closeMenu(true);
            }}
            className={doorClass(confirmClassName, DEFAULT_CONFIRM_DOOR_CLASS)}
          >
            {stageBusy && <Spinner />}
            {stageBusy ? (stageConfirm.busyLabel ?? stageConfirm.confirmLabel) : stageConfirm.confirmLabel}
          </button>
        </div>
      </>
    ) : null;

  const panelNode = open ? (
    <div id={menuId} ref={panelRef} role={role} aria-label={label} style={panelStyleFinal} className={panelClass}>
      {stageEntry !== undefined ? (
        stageNode
      ) : (
        items.map((entry, index) => {
          if (entry.type === "separator") {
            return (
              <div
                key={entry.key}
                role="separator"
                className={separatorClassName ?? DEFAULT_SEPARATOR_CLASS}
              />
            );
          }
          if (entry.type === "header") {
            return (
              <div key={entry.key} className={headerEntryClassName ?? DEFAULT_HEADER_ENTRY_CLASS}>
                {entry.content}
              </div>
            );
          }
          if (entry.type === "content") {
            return <Fragment key={entry.key}>{entry.content}</Fragment>;
          }
          return (
            <button
              key={entry.key}
              type="button"
              role={role === "menu" ? (entry.checked !== undefined ? "menuitemradio" : "menuitem") : undefined}
              aria-checked={role === "menu" && entry.checked !== undefined ? entry.checked : undefined}
              aria-expanded={entry.expanded}
              aria-busy={entry.busy || undefined}
              ref={(node) => {
                itemRefs.current[index] = node;
                entry.refCb?.(node);
              }}
              disabled={entry.disabled || entry.busy}
              aria-current={entry.active ? true : undefined}
              onFocus={() => {
                focusedRowIndexRef.current = index;
              }}
              onKeyDown={(event) => itemKey(event, index)}
              onClick={() => select(entry)}
              className={rowClass(entry, index)}
            >
              {entry.busy && <Spinner />}
              <span>{entry.busy ? (entry.busyLabel ?? entry.label) : entry.label}</span>
              {entry.meta !== undefined && (
                <span className={metaClassName ?? DEFAULT_META_CLASS}>{entry.meta}</span>
              )}
              {entry.checked === true &&
                (checkedIndicator !== undefined ? checkedIndicator : <Icon name="check" size={14} />)}
            </button>
          );
        })
      )}
    </div>
  ) : null;

  return (
    <div ref={wrapperRef} className={wrapperClassName ?? "relative"}>
      <button
        type="button"
        ref={triggerRef}
        id={triggerId}
        title={triggerTitle}
        aria-haspopup={role}
        aria-expanded={open}
        aria-controls={menuId}
        aria-label={triggerLabel}
        aria-disabled={triggerDisabled || undefined}
        onClick={() => {
          if (triggerDisabled) return;
          if (open) {
            if (!closeDisabled && !stageBusy) closeMenu(false);
          } else {
            requestOpen(true);
          }
        }}
        onKeyDown={triggerKey}
        className={triggerClass}
      >
        {triggerContent}
        {showTriggerIndicator && (
          <span className="text-muted">
            <Icon name={open ? "expandLess" : "chevronDown"} size={14} />
          </span>
        )}
      </button>
      {portal ? (panelNode !== null ? createPortal(panelNode, document.body) : null) : panelNode}
    </div>
  );
}