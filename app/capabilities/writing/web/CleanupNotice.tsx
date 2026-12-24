/**
 * The pending-cleanup notice: a local recovery cleanup failed and its
 * copies may still remain. It answers to useCleanup() alone — independent
 * of the reader's readiness, the active scene, the protection switch and
 * the zen room — because a failed cleanup is its own truth. `role="status"`
 * lets a screen reader hear it.
 */
import { useTranslation } from "@shell/lib/i18n";

export function CleanupNotice({ onRetry }: { onRetry: (() => void) | null }) {
  const t = useTranslation();
  if (!onRetry) return null;
  return (
    <div
      role="status"
      className="flex flex-wrap items-center justify-center gap-x-3 border-b border-border bg-panel px-2 py-1 text-meta text-foreground"
    >
      <span className="inline-flex items-center gap-1.5">
        <span className="h-1.5 w-1.5 rounded-full bg-warning" aria-hidden="true" />
        {t("writing.workspace.recovery.cleanup")}
      </span>
      <button
        type="button"
        onClick={onRetry}
        className="min-h-6 rounded-[var(--radius-sm)] border border-border px-2 py-0.5 font-medium transition-colors hover:bg-soft"
      >
        {t("writing.workspace.recovery.retry")}
      </button>
    </div>
  );
}
