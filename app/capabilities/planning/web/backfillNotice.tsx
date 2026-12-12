/**
 * The backfill notice — the one-time migration's own mark, spoken above the
 * surface that lists the affected chapters. A row the migration paired by
 * chapter, position and title stands as "automatically linked" until the
 * writer confirms it; this notice names how many such links the novel still
 * carries. The count is the server's own (`counts.backfill` per chapter,
 * summed by the caller); nothing here derives or stores a dismiss state.
 *
 * The module imports no other capability (rule 1).
 */
import { useTranslation } from "@shell/lib/i18n";
import { Icon } from "@shell/ui/icons";

export function BackfillNotice({ count }: { count: number }) {
  const t = useTranslation();
  if (count < 1) return null;
  return (
    <p
      data-testid="backfill-notice"
      className="flex items-start gap-2 rounded-[var(--radius-control)] border border-rule bg-card p-2.5 text-meta leading-snug text-muted shadow-card"
    >
      <span aria-hidden="true" className="mt-0.5 shrink-0 text-primary">
        <Icon name="insights" size={15} />
      </span>
      <span>{t("planning.storyboard.backfillNotice", { count })}</span>
    </p>
  );
}
