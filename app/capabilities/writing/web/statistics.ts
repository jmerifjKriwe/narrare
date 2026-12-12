/**
 * The statistics page's pure model: the chart's geometry and the figures
 * the sections read, all derived from the activity reading alone — no
 * React, no i18n, no requests. A day is active when its net is not zero;
 * the best day is the first day with the greatest net, and only when a
 * day's net is positive; the mean is the server's own one-decimal mean
 * over every day of the window, zero-days in the basis.
 */
import type { Activity, ActivityNovel, ActivityPoint } from "@shell/lib/api/client";

export const WINDOWS = [7, 30, 90, 365] as const;
export type WindowDays = (typeof WINDOWS)[number];

export type Scale = { zero: number; unit: number };

/** The vertical scale for one window: a 4-unit pad at the top and the
 *  bottom, the baseline where zero lies. The goal, when there is one,
 *  takes part in the scale so its line always lies inside the chart. */
export function scale(
  points: readonly ActivityPoint[],
  height: number,
  goal?: number | null,
): Scale {
  let top = 0;
  let bottom = 0;
  for (const point of points) {
    if (point.words > top) top = point.words;
    if (point.words < bottom) bottom = point.words;
  }
  if (goal != null && goal > top) top = goal;
  if (top === bottom) return { zero: height - 4, unit: 0 };
  const unit = (height - 8) / (top - bottom);
  return { zero: 4 + top * unit, unit };
}

export type Column = {
  day: string;
  words: number;
  x: number;
  y: number;
  width: number;
  height: number;
  today: boolean;
};

/** One column per day, oldest first; the last column is today. A negative
 *  net starts at the baseline and hangs below it. */
export function columns(
  points: readonly ActivityPoint[],
  box: { width: number; height: number; gap: number },
  goal?: number | null,
): Column[] {
  const s = scale(points, box.height, goal);
  const n = points.length;
  const width = n === 0 ? 0 : (box.width - (n - 1) * box.gap) / n;
  return points.map((point, index) => ({
    day: point.date,
    words: point.words,
    x: index * (width + box.gap),
    y: point.words > 0 ? s.zero - point.words * s.unit : s.zero,
    width,
    height: Math.abs(point.words) * s.unit,
    today: index === n - 1,
  }));
}

/** The y of the daily goal's line on a scale. */
export function goalY(s: Scale, goal: number): number {
  return s.zero - goal * s.unit;
}

export type AtelierFigures = {
  total: number;
  meanPerDay: number;
  bestDay: ActivityPoint | null;
  activeDays: number;
  goalMetDays: number | null;
};

function bestDayOf(points: readonly ActivityPoint[]): ActivityPoint | null {
  let best: ActivityPoint | null = null;
  for (const point of points) {
    if (point.words > 0 && (best === null || point.words > best.words)) best = point;
  }
  return best;
}

function activeDaysOf(points: readonly ActivityPoint[]): number {
  return points.reduce((count, point) => count + (point.words !== 0 ? 1 : 0), 0);
}

/** The atelier strip's window figures. The goal-met count stands only
 *  with a goal; without one it is absent, never zero. */
export function atelierFigures(
  points: readonly ActivityPoint[],
  goal: number | null,
): AtelierFigures {
  const total = points.reduce((sum, point) => sum + point.words, 0);
  return {
    total,
    meanPerDay: points.length === 0 ? 0 : Math.round((total / points.length) * 10) / 10,
    bestDay: bestDayOf(points),
    activeDays: activeDaysOf(points),
    goalMetDays:
      goal === null ? null : points.reduce((count, p) => count + (p.words >= goal ? 1 : 0), 0),
  };
}

export type BookRow = {
  novelId: string;
  title: string;
  total: number;
  share: number | null;
  activeDays: number;
  bestDay: ActivityPoint | null;
};

/** One row per book, largest window total first, ties by title. The share
 *  is withheld when it would mislead: the atelier total is not positive,
 *  or the book's own total is negative. */
export function bookRows(novels: readonly ActivityNovel[], atelierTotal: number): BookRow[] {
  const rows = novels.map((novel) => {
    const total = novel.points.reduce((sum, point) => sum + point.words, 0);
    return {
      novelId: novel.novel_id,
      title: novel.title,
      total,
      share:
        atelierTotal > 0 && total >= 0 ? Math.round((total / atelierTotal) * 1000) / 10 : null,
      activeDays: activeDaysOf(novel.points),
      bestDay: bestDayOf(novel.points),
    };
  });
  return rows.sort((a, b) => b.total - a.total || (a.title < b.title ? -1 : a.title > b.title ? 1 : 0));
}

/** The series the chart draws: the atelier's for all books, the chosen
 *  book's own for one — empty when that book is not in the reading. */
export function seriesFor(
  activity: Activity,
  novelId: string | null,
): readonly ActivityPoint[] {
  if (novelId === null) return activity.points;
  return activity.novels.find((novel) => novel.novel_id === novelId)?.points ?? [];
}