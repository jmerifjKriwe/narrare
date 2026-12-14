import { describe, expect, it } from "vitest";

import type { Activity, ActivityNovel, ActivityPoint } from "@shell/lib/api/client";

import { atelierFigures, bookRows, columns, goalY, scale, seriesFor } from "./statistics";

function points(words: number[]): ActivityPoint[] {
  return words.map((count, index) => ({
    date: `2026-12-${String(index + 1).padStart(2, "0")}`,
    words: count,
  }));
}

function novel(id: string, title: string, words: number[]): ActivityNovel {
  return { novel_id: id, title, points: points(words) };
}

function row(
  series: ActivityPoint[],
  novels: ActivityNovel[],
  goal: number | null,
  weeklyAverage = 128.6,
): Activity {
  const today = series.at(-1)?.words ?? 0;
  return {
    points: series,
    novels,
    streak_days: 3,
    weekly_average: weeklyAverage,
    today_words: today,
    daily_goal_words: goal,
    goal_met: goal !== null && today >= goal,
    goal_remaining: goal !== null ? Math.max(0, goal - today) : 0,
  };
}

const MIXED = points([0, 25, 50, -25]);
const BOX = { width: 46, height: 83, gap: 2 };

describe("the chart's scale and columns", () => {
  it("scales around one baseline, places every day, marks the last as today, lays a negative net below the line", () => {
    expect(scale(MIXED, 83)).toEqual({ zero: 54, unit: 1 });
    expect(columns(MIXED, BOX)).toEqual([
      { day: "2026-12-01", words: 0, x: 0, width: 10, y: 54, height: 0, today: false },
      { day: "2026-12-02", words: 25, x: 12, width: 10, y: 29, height: 25, today: false },
      { day: "2026-12-03", words: 50, x: 24, width: 10, y: 4, height: 50, today: false },
      { day: "2026-12-04", words: -25, x: 36, width: 10, y: 54, height: 25, today: true },
    ]);
  });

  it("an all-zero window keeps a baseline at the bottom and no scale", () => {
    expect(scale(points([0, 0, 0]), 58)).toEqual({ zero: 54, unit: 0 });
    expect(
      columns(points([0, 0, 0]), { ...BOX, height: 58 }).map((c) => [c.y, c.height]),
    ).toEqual([
      [54, 0],
      [54, 0],
      [54, 0],
    ]);
  });

  it("a window of deletions only scales below the baseline", () => {
    expect(scale(points([-10, -40, -20]), 58)).toEqual({ zero: 4, unit: 1.25 });
  });

  it("the goal line lies inside the chart and takes part in the scale", () => {
    expect(goalY(scale(points([0, 0, 0]), 58, 50), 50)).toBe(4);
  });

  it("one day fills the box, 365 days still get a column each", () => {
    expect(columns(points([30]), BOX)[0]).toMatchObject({ x: 0, width: 46, today: true });
    expect(
      columns(points(Array<number>(365).fill(3)), { width: 730, height: 58, gap: 0 }),
    ).toHaveLength(365);
  });
});

describe("the page's figures", () => {
  const WEEK = points([0, 300, -100, 0, 450, 50, 200]);
  const DEAD = novel("11111111-1111-4111-8111-111111111111", "Dead Signal", [
    600, 0, 0, 0, 0, 0, 0,
  ]);
  const KLANG = novel("22222222-2222-4222-8222-222222222222", "Klang der Gezeiten", [
    0, 0, 0, 0, 300, 0, 0,
  ]);
  const NOTES = novel("33333333-3333-4333-8333-333333333333", "Notizenbuch", [
    0, 0, 0, 0, 0, 100, 0,
  ]);

  it("derives the atelier figures from the window's series, with the server's one-decimal mean", () => {
    expect(atelierFigures(WEEK, 200)).toEqual({
      total: 900,
      meanPerDay: 128.6,
      bestDay: WEEK[4],
      activeDays: 5,
      goalMetDays: 3,
    });
  });

  it("counts no goal-met day without a goal and names no best day when nothing is net positive", () => {
    expect(atelierFigures(WEEK, null).goalMetDays).toBeNull();
    expect(atelierFigures(points([0, -5, -20]), 100)).toEqual({
      total: -25,
      meanPerDay: -8.3,
      bestDay: null,
      activeDays: 2,
      goalMetDays: 0,
    });
  });

  it("matches the reading's weekly average on the thirty-day window", () => {
    const month = points(Array<number>(30).fill(0).map((_, index) => (index === 29 ? 100 : 0)));
    expect(atelierFigures(month, null).meanPerDay).toBe(3.3);
  });

  it("orders the books by window total and shares the atelier total", () => {
    const rows = bookRows([NOTES, KLANG, DEAD], 1000);
    expect(rows).toHaveLength(3);
    const [first, second, third] = rows;
    expect([first!.total, second!.total, third!.total]).toEqual([600, 300, 100]);
    expect([first!.share, second!.share, third!.share]).toEqual([60, 30, 10]);
    expect([first!.title, first!.activeDays, first!.bestDay?.words]).toEqual([
      "Dead Signal",
      1,
      600,
    ]);
  });

  it("withholds the share when it would mislead", () => {
    const deadOnly = bookRows([DEAD], 0);
    expect(deadOnly[0]).toBeDefined();
    expect(deadOnly[0]!.share).toBeNull();
    const shortened = bookRows(
      [novel("44444444-4444-4444-8444-444444444444", "Kürzungen", [0, -50, 0, 0, 0, 0, 0])],
      40,
    );
    expect(shortened[0]).toBeDefined();
    expect(shortened[0]!.share).toBeNull();
  });

  it("reads the atelier's series for all books and the book's own for one", () => {
    const activity = row(WEEK, [DEAD], 200);
    expect(seriesFor(activity, null)).toBe(WEEK);
    expect(seriesFor(activity, DEAD.novel_id)).toBe(DEAD.points);
    expect(seriesFor(activity, "55555555-5555-4555-8555-555555555555")).toEqual([]);
  });
});