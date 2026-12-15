import { Link } from "@tanstack/react-router";

import type { Activity } from "@shell/lib/api/client";
import { formatDay, formatNumber } from "@shell/lib/format";
import { useTranslation } from "@shell/lib/i18n";

import { goalState, todayState } from "./activity";
import { atelierFigures } from "./statistics";

/** The atelier strip: the window's own figures from its series, then
 *  today's goal block and the current streak from the reading — those
 *  two do not move with the window, and the copy says so. The strip is
 *  atelier-wide; a book selection never narrows it. */
export function StatisticsStrip({ activity }: { activity: Activity }) {
  const t = useTranslation();
  const figures = atelierFigures(activity.points, activity.daily_goal_words);
  const state = goalState(activity);
  const todayLine = t("writing.shelf.banner.today", {
    state: todayState(activity.today_words),
    count: activity.today_words,
  });

  const figure = (label: string, value: string) => (
    <div className="px-4 py-4">
      <dt className="text-meta text-muted">{label}</dt>
      <dd className="mt-1 text-lg font-semibold tabular-nums text-foreground">{value}</dd>
    </div>
  );

  return (
    <section
      aria-label={t("writing.statistics.strip.label")}
      className="rounded-[var(--radius-surface)] border border-border bg-surface-container-lowest"
    >
      <dl
        data-atelier-strip
        className="grid grid-cols-2 divide-border md:grid-cols-4 xl:grid-cols-7"
      >
        {figure(t("writing.statistics.strip.total"), formatNumber(figures.total))}
        {figure(t("writing.statistics.strip.meanPerDay"), formatNumber(figures.meanPerDay))}
        {figure(
          t("writing.statistics.strip.bestDay"),
          figures.bestDay === null
            ? t("writing.statistics.books.shareUnavailable")
            : formatDay(figures.bestDay.date, { day: "numeric", month: "long" }),
        )}
        {figure(t("writing.statistics.strip.activeDays"), formatNumber(figures.activeDays))}
        {figures.goalMetDays !== null &&
          figure(
            t("writing.statistics.strip.goalMetDays"),
            formatNumber(figures.goalMetDays),
          )}
        <div className="px-4 py-4">
          <dt className="text-meta text-muted">
            {activity.daily_goal_words !== null
              ? t("writing.shelf.banner.dailyGoal")
              : t("writing.shelf.banner.noGoal")}
          </dt>
          <dd className="mt-1 text-body text-foreground">
            <span>
              {todayLine}
              {state === "open"
                ? ` ${t("writing.shelf.banner.dailyRemaining", { count: activity.goal_remaining })}`
                : ""}
              {state === "met" ? ` ${t("writing.shelf.banner.dailyMet")}` : ""}
            </span>{" "}
            <Link
              to="/settings"
              className="font-semibold text-primary underline-offset-2 hover:underline focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus"
            >
              {t("writing.statistics.strip.adjustGoal")}
            </Link>
          </dd>
        </div>
        {figure(t("writing.statistics.strip.streak"), formatNumber(activity.streak_days))}
      </dl>
    </section>
  );
}