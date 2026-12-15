import { forwardRef, type ButtonHTMLAttributes, type ReactNode } from "react";

import { FOCUS } from "./card";
import { Spinner } from "./spinner";

/**
 * The shared Button (Task 4, D3/D6): the 28/32/36/40 ladder (D15 —
 * xs/sm/md/lg), plus a 24px dense rung below it at the WCAG floor for
 * dense rows: the dense glyph box may shrink, the
 * hit area never does. The primary hover is the terracotta at 90% (the
 * one correct spelling the audit found), retiring the copied
 * `hover:opacity-95` at migration in Tasks 5-10. Transitions name their
 * properties (`transition-colors`); a busy button disables, says so via
 * `aria-busy` and turns the shared spinner (W8's primitive support — the
 * submit-stays-enabled-until-the-request policy itself is the form's, in
 * the seams that own the forms).
 */
export type ButtonVariant = "primary" | "secondary" | "ghost" | "destructive";
export type ButtonSize = "dense" | "xs" | "sm" | "md" | "lg";

const VARIANTS: Record<ButtonVariant, string> = {
  primary: "bg-primary font-semibold text-primary-foreground hover:bg-primary/90",
  secondary: "border border-border bg-card text-foreground hover:bg-soft",
  ghost: "text-muted hover:bg-soft hover:text-foreground",
  destructive: "border border-danger text-danger hover:bg-danger/10",
};

const SIZES: Record<ButtonSize, string> = {
  dense: "h-6 min-w-6 px-2 text-meta",
  xs: "h-7 px-2.5 text-meta",
  sm: "h-8 px-3 text-meta",
  md: "h-9 px-3.5 text-label",
  lg: "h-10 px-4 text-label",
};

/** The button face as a class string, for the anchor that wears it (a
 *  sibling door styled as the one action). The Button component is this
 *  face on a real <button>. */
export function buttonClassName({
  variant = "primary",
  size = "md",
  className,
}: {
  variant?: ButtonVariant;
  size?: ButtonSize;
  className?: string;
} = {}): string {
  return `inline-flex items-center justify-center gap-1.5 rounded-[var(--radius-control)] transition-colors disabled:cursor-not-allowed disabled:opacity-60 ${VARIANTS[variant]} ${SIZES[size]} ${FOCUS} ${className ?? ""}`;
}

export type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: ButtonVariant;
  size?: ButtonSize;
  /** The request is running: disabled, `aria-busy`, spinner in front of
   *  the label. While busy the label swaps to `busyLabel` when given;
   *  otherwise it stays unmoved. */
  busy?: boolean;
  /** The label shown while `busy`; ignored while not busy. */
  busyLabel?: ReactNode;
  children: ReactNode;
};

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = "primary", size = "md", busy = false, busyLabel, className, disabled, type = "button", children, ...props },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type}
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      className={buttonClassName({ variant, size, ...(className !== undefined ? { className } : {}) })}
      {...props}
    >
      {busy && <Spinner />}
      {busy ? (busyLabel ?? children) : children}
    </button>
  );
});