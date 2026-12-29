import { useState, type ReactNode } from "react";

import { useLocalizedError } from "@shell/lib/api/errors";
import { useTranslation } from "@shell/lib/i18n";
import { usePageTitle } from "@shell/lib/pageTitle";
import { useActivityQuery } from "./writingQuery";
import { Icon } from "@shell/ui/icons";

import { seriesFor, type WindowDays } from "./statistics";
import { StatisticsBooks } from "./StatisticsBooks";
import { StatisticsChart } from "./StatisticsChart";
import { StatisticsStrip } from "./StatisticsStrip";
import { StatisticsWindowSwitch } from "./StatisticsWindowSwitch";
import { Bone } from "./ShelfStates";
import { FOCUS, SERIF } from "@shell/ui/card";

/** The statistics page (#1037): the shelf banner's door opens here. One
 *  reading per window feeds every section; the book choice narrows the
 *  chart alone, the atelier strip never moves with it, and the goal line
 *  stands only with all books shown. The URL carries no state — every
 *  visit starts at thirty days and all books. */
export function StatisticsPage() {
  const t = useTranslation();
  const localized = useLocalizedError();
  usePageTitle(t("writing.statistics.title"));
  const [days, setDays] = useState<WindowDays>(30);
  const [novelId, setNovelId] = useState<string | null>(null);
  const query = useActivityQuery(days);

  const pickWindow = (next: WindowDays) => {
    setDays(next);
    setNovelId(null);
  };

  const header = (
    <div className="flex flex-col justify-between gap-4 lg:flex-row lg:items-end">
      <h1 className={`${SERIF} text-3xl font-semibold tracking-tight text-primary`}>
        {t("writing.statistics.title")}
      </h1>
      <StatisticsWindowSwitch days={days} onPick={pickWindow} />
    </div>
  );

  let body: ReactNode;
  if (query.isPending) {
    body = (
      <div role="status" className="space-y-6">
        <Bone className="h-28 w-full" radius="rounded-[var(--radius-surface)]" />
        <Bone className="h-72 w-full" radius="rounded-[var(--radius-surface)]" />
        <Bone className="h-40 w-full" radius="rounded-[var(--radius-surface)]" />
      </div>
    );
  } else if (query.isError || query.data === undefined) {
    body = (
      <div
        role="alert"
        className="flex items-start gap-3 rounded-[var(--radius-surface)] border border-border bg-surface-container-lowest p-6"
      >
        <span className="mt-0.5 shrink-0 text-danger">
          <Icon name="warning" size={22} />
        </span>
        <div className="space-y-1">
          <h2 className="text-emph text-foreground">{t("writing.shelf.banner.error.title")}</h2>
          <p className="font-mono text-meta text-danger">{localized(query.error)}</p>
          <p className="text-meta text-muted">{t("writing.shelf.banner.error.body")}</p>
          <button
            type="button"
            onClick={() => void query.refetch()}
            disabled={query.isFetching}
            className={`mt-1 inline-flex items-center justify-center gap-2 rounded-[var(--radius-control)] border border-border bg-surface-container-lowest px-3.5 py-2 text-label font-semibold text-foreground shadow-card transition-[border-color,scale,opacity] hover:border-primary active:scale-[0.98] ${FOCUS} ${query.isFetching ? "cursor-not-allowed opacity-50" : ""}`}
          >
            <span className="text-primary">
              <Icon name="refresh" size={14} />
            </span>
            {query.isFetching ? t("writing.shelf.error.retrying") : t("writing.shelf.error.retry")}
          </button>
        </div>
      </div>
    );
  } else {
    const data = query.data;
    // A selected book that is no longer in the reading (deleted elsewhere,
    // or aged out of the window across UTC midnight) falls back to all
    // books instead of an empty series under its name.
    const selectedId =
      novelId !== null && data.novels.some((novel) => novel.novel_id === novelId)
        ? novelId
        : null;
    const series = seriesFor(data, selectedId);
    const atelierTotal = data.points.reduce((sum, point) => sum + point.words, 0);
    body = (
      <>
        <StatisticsStrip activity={data} />
        <StatisticsChart
          key={`${days}:${selectedId ?? "all"}`}
          series={series}
          goal={selectedId === null ? data.daily_goal_words : null}
          days={days}
        />
        <StatisticsBooks
          novels={data.novels}
          atelierTotal={atelierTotal}
          novelId={selectedId}
          onSelect={setNovelId}
        />
      </>
    );
  }

  return (
    <div className="flex min-h-full w-full flex-col selection:bg-secondary-container selection:text-secondary-container-foreground">
      <div className="mx-auto w-full max-w-7xl flex-1 space-y-6 px-4 py-8 lg:px-8">
        {header}
        {body}
      </div>
    </div>
  );
}