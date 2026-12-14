import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from "react";

import { FOCUS } from "./card";
import { Icon } from "./icons";

/**
 * The shared Menu (Task 4, D6): the keyboard walk copied from TopBar and
 * IconRail stands one last time, here — trigger arrows open, item arrows
 * walk with wrap over the enabled rows, Home/End jump, Enter/Space
 * choose, Escape closes back onto the trigger, Tab closes onto the
 * trigger and walks on, an outside press only closes. Opening focuses
 * the first enabled row.
 */
export type MenuEntry =
  | {
      type?: "item";
      key: string;
      label: ReactNode;
      meta?: ReactNode;
      active?: boolean;
      disabled?: boolean;
      onSelect?: () => void;
    }
  | { type: "separator"; key: string }
  | { type: "header"; key: string; content: ReactNode };

/** The shared walk's next row index: ArrowDown/ArrowUp cycle with wrap,
 * Home/End jump. `current` is the focused row's index, or -1 when focus
 * stands outside the rows (ArrowDown then lands on the first). */
export function menuWalkIndex(length: number, current: number, key: string): number {
  if (key === "Home") return 0;
  if (key === "End") return length - 1;
  if (key === "ArrowDown") return (current + 1) % length;
  return current <= 0 ? length - 1 : current - 1;
}

export function Menu({
  label,
  triggerLabel,
  triggerContent,
  triggerClassName,
  items,
  align = "start",
  className,
}: {
  label: string;
  triggerLabel: string;
  triggerContent: ReactNode;
  triggerClassName?: string;
  items: readonly MenuEntry[];
  align?: "start" | "end";
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const wrapperRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const itemRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const menuId = useId().replace(/:/g, "");
  const enabled = items.flatMap((entry, index) =>
    (entry.type === undefined || entry.type === "item") && !entry.disabled ? [index] : [],
  );
  const firstEnabled = enabled[0];

  const close = useCallback((returnFocus: boolean) => {
    setOpen(false);
    if (returnFocus) triggerRef.current?.focus({ preventScroll: true });
  }, []);

  function select(entry: Extract<MenuEntry, { type?: "item" }>) {
    entry.onSelect?.();
    close(true);
  }

  // Focus lands on the first enabled row when the menu opens — the
  // primitive dep, so a re-render while open never steals focus back.
  useEffect(() => {
    if (!open) return;
    if (firstEnabled !== undefined) itemRefs.current[firstEnabled]?.focus({ preventScroll: true });
  }, [open, firstEnabled]);

  useEffect(() => {
    if (!open) return;
    function onKey(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      event.preventDefault();
      close(true);
    }
    function onDown(event: MouseEvent) {
      if (wrapperRef.current && !wrapperRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onDown);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onDown);
    };
  }, [open, close]);

  function triggerKey(event: React.KeyboardEvent<HTMLButtonElement>) {
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    setOpen(true);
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
      close(true);
      return;
    } else return;
    event.preventDefault();
    if (next !== undefined) itemRefs.current[next]?.focus({ preventScroll: true });
  }

  return (
    <div ref={wrapperRef} className="relative">
      <button
        type="button"
        ref={triggerRef}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={menuId}
        aria-label={triggerLabel}
        onClick={() => setOpen((previous) => !previous)}
        onKeyDown={triggerKey}
        className={`flex items-center gap-2 rounded-[var(--radius-control)] border border-border bg-surface-container-low px-2.5 py-1.5 text-meta font-medium text-foreground transition-colors hover:border-outline-variant ${FOCUS} ${triggerClassName ?? ""}`}
      >
        {triggerContent}
        <span className="text-muted">
          <Icon name={open ? "expandLess" : "chevronDown"} size={14} />
        </span>
      </button>
      {open && (
        <div
          id={menuId}
          role="menu"
          aria-label={label}
          className={`absolute top-full z-50 mt-1.5 min-w-56 rounded-[var(--radius-control)] border border-border bg-surface-container-lowest p-1 shadow-overlay ${
            align === "end" ? "right-0" : "left-0"
          } ${className ?? ""}`}
        >
          {items.map((entry, index) => {
            if (entry.type === "separator") {
              return <div key={entry.key} role="separator" className="my-1 border-t border-rule" />;
            }
            if (entry.type === "header") {
              return (
                <div key={entry.key} className="border-b border-rule px-3 py-2">
                  {entry.content}
                </div>
              );
            }
            return (
              <button
                key={entry.key}
                type="button"
                role="menuitem"
                ref={(node) => {
                  itemRefs.current[index] = node;
                }}
                disabled={entry.disabled}
                aria-current={entry.active ? true : undefined}
                onKeyDown={(event) => itemKey(event, index)}
                onClick={() => select(entry)}
                className={`flex w-full items-center justify-between gap-2 rounded-[var(--radius-sm)] px-3 py-2 text-left text-meta transition-colors ${FOCUS} ${
                  entry.active
                    ? "bg-surface-container font-semibold text-primary"
                    : "text-foreground hover:bg-surface-container"
                } ${entry.disabled ? "cursor-not-allowed opacity-50" : ""}`}
              >
                <span>{entry.label}</span>
                {entry.meta !== undefined && <span className="text-muted">{entry.meta}</span>}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}