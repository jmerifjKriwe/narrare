import type { ReactNode } from "react";

/**
 * The shared SubBar (Task 4, D6): the six hand-rolled subnav blocks'
 * geometry in one strip — bordered, on the low surface, the page chip
 * left, the sibling doors and filters beside it, the page's actions at
 * the right. The strip itself carries no navigation semantics; the
 * doors inside it keep their own roles (migrations in Tasks 7-8).
 */
export function SubBar({
  label,
  actions,
  className,
  children,
}: {
  /** The page chip at the strip's head — the drafts' view label, icon
   *  included where the chip carries one. */
  label?: ReactNode;
  actions?: ReactNode;
  className?: string;
  children?: ReactNode;
}) {
  return (
    <div
      className={`flex shrink-0 flex-wrap items-center gap-2 border-b border-border bg-surface-container-low px-4 py-2 ${
        actions !== undefined ? "justify-between" : ""
      } ${className ?? ""}`}
    >
      {label !== undefined && (
        <span className="flex items-center gap-1.5 rounded-full border border-rule bg-card px-3 py-1 text-meta font-semibold text-foreground shadow-card">
          {label}
        </span>
      )}
      <div className="flex flex-wrap items-center gap-2">{children}</div>
      {actions !== undefined && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}