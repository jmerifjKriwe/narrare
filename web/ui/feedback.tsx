import { useEffect, useState, type ReactNode } from "react";

import { Button } from "./button";
import { Icon } from "./icons";
import { Spinner } from "./spinner";

/**
 * The feedback family (Task 4, D6): the `animate-pulse` loaders and the
 * copied `role=alert` faces, standardised once. Skeleton is the pulse
 * placeholder every loader spelled locally; LoadingState is ShellStatus'
 * discipline generalised (visible line for the eye, a live region the
 * reader hears only as a change); EmptyState is the honest gap's panel;
 * ErrorState is the page-state error card — title, cause in the reader's
 * language, and the retry that asks again through the shared Button.
 * Inline `role=alert` here is for page-state errors; field errors ride
 * the Input's error slot (D9).
 */
export function Skeleton({ className }: { className?: string }) {
  return (
    <div
      aria-hidden="true"
      className={`animate-pulse rounded-[var(--radius-sm)] bg-soft ${className ?? ""}`}
    />
  );
}

export function LoadingState({ label, testId }: { label: string; testId?: string }) {
  const [spoken, setSpoken] = useState("");
  useEffect(() => {
    setSpoken(label);
  }, [label]);
  return (
    <div data-testid={testId} className="flex flex-col items-center gap-3 px-8 py-10 text-center">
      <Spinner />
      <p aria-hidden="true" className="text-body text-muted">
        {label}
      </p>
      <span role="status" aria-live="polite" className="sr-only">
        {spoken}
      </span>
    </div>
  );
}

export function EmptyState({
  title,
  description,
  icon,
  className,
  children,
}: {
  title: string;
  description?: string;
  icon?: ReactNode;
  className?: string;
  children?: ReactNode;
}) {
  return (
    <div
      className={`flex flex-col items-center gap-2 rounded-[var(--radius-surface)] border border-border bg-panel p-8 text-center ${className ?? ""}`}
    >
      {icon !== undefined && <span className="text-muted">{icon}</span>}
      <p className="text-body font-semibold text-foreground">{title}</p>
      {description !== undefined && (
        <p className="max-w-sm text-meta leading-relaxed text-muted">{description}</p>
      )}
      {children !== undefined && <div className="mt-2 flex flex-wrap justify-center gap-2">{children}</div>}
    </div>
  );
}

export function ErrorState({
  title,
  description,
  detail,
  onRetry,
  retryLabel,
  retryBusy = false,
}: {
  title: string;
  description?: string;
  /** The localised cause, mono, under the description. */
  detail?: string;
  // The retry is one shape, not two optional halves: a handler without
  // its label (or the reverse) is a compile error, never a silent
  // missing button.
} & (
  | { onRetry: () => void; retryLabel: string; retryBusy?: boolean }
  | { onRetry?: undefined; retryLabel?: undefined; retryBusy?: undefined }
)) {
  return (
    <div role="alert" className="flex items-center justify-center p-6">
      <div className="w-full max-w-sm space-y-3 rounded-[var(--radius-surface)] border border-danger/30 bg-danger/5 p-5 text-center shadow-card">
        <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-full border border-danger/30 bg-panel text-danger">
          <Icon name="warning" size={20} />
        </div>
        <p className="text-body font-semibold text-danger">{title}</p>
        {description !== undefined && (
          <p className="text-meta leading-relaxed text-muted">{description}</p>
        )}
        {detail !== undefined && <p className="font-mono text-meta text-danger">{detail}</p>}
        {onRetry !== undefined && retryLabel !== undefined && (
          <div className="flex items-center justify-center pt-1">
            <Button size="sm" busy={retryBusy} onClick={onRetry}>
              {retryLabel}
            </Button>
          </div>
        )}
      </div>
    </div>
  );
}