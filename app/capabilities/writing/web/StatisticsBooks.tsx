import type { ActivityNovel } from "@shell/lib/api/client";
import { formatDay, formatNumber } from "@shell/lib/format";
import { useTranslation } from "@shell/lib/i18n";

import { bookRows } from "./statistics";
import { FOCUS } from "@shell/ui/card";

/** The book choice and the per-book table: one select above the chart's
 *  table, every book with its window total, share, active days and best
 *  day; an empty atelier shows the honest note instead. Selecting a book
 *  is the page's state — this section only reports it. */
export function StatisticsBooks({
  novels,
  atelierTotal,
  novelId,
  onSelect,
}: {
  novels: readonly ActivityNovel[];
  atelierTotal: number;
  novelId: string | null;
  onSelect: (novelId: string | null) => void;
}) {
  const t = useTranslation();
  if (novels.length === 0) {
    return (
      <p className="rounded-[var(--radius-surface)] border border-border bg-surface-container-lowest px-4 py-6 text-body text-muted">
        {t("writing.statistics.books.empty")}
      </p>
    );
  }
  const rows = bookRows(novels, atelierTotal);
  return (
    <section className="space-y-3">
      <label className="inline-flex max-w-full items-center gap-2 text-label text-foreground">
        {t("writing.statistics.books.pick")}
        <select
          value={novelId ?? ""}
          onChange={(event) => onSelect(event.target.value === "" ? null : event.target.value)}
          className={`min-w-0 max-w-full flex-1 rounded-[var(--radius-control)] border border-border bg-surface-container-lowest px-3 py-2 text-label sm:flex-none ${FOCUS}`}
        >
          <option value="">{t("writing.statistics.books.all")}</option>
          {novels.map((novel) => (
            <option key={novel.novel_id} value={novel.novel_id}>
              {novel.title}
            </option>
          ))}
        </select>
      </label>
      <div
        // biome-ignore lint/a11y/noNoninteractiveTabindex: the tab stop is the keyboard's way into scrolling this region (axe scrollable-region-focusable); no interactive role fits a scroll area.
        tabIndex={0}
        className="overflow-x-auto rounded-[var(--radius-surface)] border border-border bg-surface-container-lowest"
      >
        <table className="w-full border-collapse text-body">
          <caption className="sr-only">{t("writing.statistics.books.label")}</caption>
          <thead>
            <tr className="border-b border-border text-left text-meta text-muted">
              <th scope="col" className="px-4 py-3 font-medium">
                {t("writing.statistics.books.title")}
              </th>
              <th scope="col" className="px-4 py-3 font-medium">
                {t("writing.statistics.books.total")}
              </th>
              <th scope="col" className="px-4 py-3 font-medium">
                {t("writing.statistics.books.share")}
              </th>
              <th scope="col" className="px-4 py-3 font-medium">
                {t("writing.statistics.books.activeDays")}
              </th>
              <th scope="col" className="px-4 py-3 font-medium">
                {t("writing.statistics.books.bestDay")}
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr
                key={row.novelId}
                aria-current={row.novelId === novelId ? "true" : undefined}
                className={
                  row.novelId === novelId
                    ? "bg-surface-container-low"
                    : undefined
                }
              >
                <th scope="row" className="px-4 py-3 text-left font-semibold text-foreground">
                  {row.title}
                </th>
                <td className="px-4 py-3 tabular-nums">
                  {t("writing.statistics.books.words", { count: row.total })}
                </td>
                <td className="px-4 py-3 tabular-nums">
                  {row.share === null
                    ? t("writing.statistics.books.shareUnavailable")
                    : `${formatNumber(row.share)} %`}
                </td>
                <td className="px-4 py-3 tabular-nums">{formatNumber(row.activeDays)}</td>
                <td className="px-4 py-3">
                  {row.bestDay === null
                    ? t("writing.statistics.books.shareUnavailable")
                    : formatDay(row.bestDay.date, { day: "numeric", month: "long" })}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}