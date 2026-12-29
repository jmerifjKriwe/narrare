import { useEffect, useRef, useState } from "react";

import type { ActivityPoint } from "@shell/lib/api/client";
import { formatDay } from "@shell/lib/format";
import { useTranslation } from "@shell/lib/i18n";

import { columns, goalY, scale } from "./statistics";
import { FOCUS } from "@shell/ui/card";

const BOX_HEIGHT = 250;
/** The daily chart: one column per day of the window, today last and
 *  marked, zero days a visible tick on the baseline, a negative net
 *  below it. One tab stop; the arrow keys walk the days, hover and focus
 *  alike raise the readout card at the column. The goal line stands only
 *  with all books shown — the page passes null otherwise — because the
 *  goal is the atelier's. On a narrow viewport the columns keep their
 *  width inside a horizontally scrolling region; the page never does. */
export function StatisticsChart({
  series,
  goal,
  days,
}: {
  series: readonly ActivityPoint[];
  goal: number | null;
  days: number;
}) {
  const t = useTranslation();
  const [focused, setFocused] = useState(series.length - 1);
  const [hovered, setHovered] = useState<number | null>(null);
  const scrollerRef = useRef<HTMLDivElement>(null);
  // Defensive clamp: the page never renders an empty series, but a
  // slider value must stay in range even then.
  const active = Math.max(0, Math.min(hovered ?? focused, Math.max(0, series.length - 1)));

  const width = Math.max(730, series.length * 5);
  const box = { width, height: BOX_HEIGHT, gap: 2 };
  const cols = columns(series, box, goal);
  const s = scale(series, BOX_HEIGHT, goal);
  const activeColumn = cols[active];
  const readoutText =
    activeColumn === undefined
      ? undefined
      : `${formatDay(activeColumn.day, { day: "numeric", month: "long" })} · ${t("writing.statistics.chart.words", { count: activeColumn.words })}`;
  const focusedColumn = cols[focused];
  const focusedX = focusedColumn?.x;
  const focusedWidth = focusedColumn?.width;

  // Keep the keyboard-selected day inside the visible region: when the
  // chart scrolls horizontally, scrolling follows the focus. The deps are
  // the focused column's geometry, not the columns array — that array is
  // rebuilt every render, and depending on it would reset a reader's
  // manual scrolling on every hover.
  useEffect(() => {
    const scroller = scrollerRef.current;
    if (scroller === null || focusedX === undefined || focusedWidth === undefined) return;
    const target = focusedX + focusedWidth / 2 - scroller.clientWidth / 2;
    scroller.scrollLeft = Math.min(
      Math.max(0, target),
      Math.max(0, scroller.scrollWidth - scroller.clientWidth),
    );
  }, [focusedX, focusedWidth]);

  const onKeyDown = (event: React.KeyboardEvent) => {
    // A key press is the reader's latest word: a stationary hover must
    // not keep the readout on its day while the keys move the focus.
    setHovered(null);
    if (event.key === "ArrowLeft") {
      event.preventDefault();
      setFocused((index) => Math.max(0, index - 1));
    } else if (event.key === "ArrowRight") {
      event.preventDefault();
      setFocused((index) => Math.min(series.length - 1, index + 1));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setFocused((index) => Math.min(series.length - 1, index + 1));
    } else if (event.key === "ArrowDown") {
      event.preventDefault();
      setFocused((index) => Math.max(0, index - 1));
    } else if (event.key === "Home") {
      event.preventDefault();
      setFocused(0);
    } else if (event.key === "End") {
      event.preventDefault();
      setFocused(series.length - 1);
    }
  };

  return (
    <section className="rounded-[var(--radius-surface)] border border-border bg-surface-container-lowest p-4 lg:p-6">
      <h2 className="text-emph text-foreground">
        {t("writing.statistics.chart.title", { days })}
      </h2>
      <div ref={scrollerRef} className="mt-4 overflow-x-auto">
        <div className="relative w-full" style={{ minWidth: width }}>
          {activeColumn !== undefined && (
            <p
              data-readout
              className="pointer-events-none absolute top-0 z-10 -translate-x-1/2 rounded-[var(--radius-sm)] border border-border bg-surface-container-lowest px-2 py-1 text-label whitespace-nowrap text-foreground shadow-card"
              style={{
                left: `min(max(${((activeColumn.x + activeColumn.width / 2) / width) * 100}%, 90px), calc(100% - 90px))`,
              }}
            >
              {readoutText}
            </p>
          )}
          <div
            role="slider"
            data-statistics-chart
            tabIndex={0}
            aria-label={t("writing.statistics.chart.label", { days })}
            aria-valuemin={0}
            aria-valuemax={Math.max(0, series.length - 1)}
            aria-valuenow={active}
            aria-valuetext={readoutText}
            onKeyDown={onKeyDown}
            className={`rounded-[var(--radius-control)] ${FOCUS}`}
          >
          <svg
            viewBox={`0 0 ${width} ${BOX_HEIGHT}`}
            className="block w-full"
            aria-hidden="true"
            focusable="false"
          >
            <line
              x1={0}
              x2={width}
              y1={s.zero}
              y2={s.zero}
              stroke="var(--color-border)"
              strokeWidth={1}
            />
            {goal !== null && (
              <g data-goal-line>
                <line
                  x1={0}
                  x2={width}
                  y1={goalY(s, goal)}
                  y2={goalY(s, goal)}
                  stroke="var(--color-primary)"
                  strokeWidth={1}
                  strokeDasharray="4 3"
                />
                <text
                  x={width - 4}
                  y={Math.max(12, goalY(s, goal) - 6)}
                  textAnchor="end"
                  className="fill-muted text-meta"
                >
                  {t("writing.statistics.chart.goalLine", { count: goal })}
                </text>
              </g>
            )}
            {cols.map((column, index) => {
              const isFocused = index === active;
              const visibleHeight = column.words === 0 ? 3 : column.height;
              const visibleY = column.words === 0 ? s.zero - 3 : column.y;
              return (
                // biome-ignore lint/a11y/noStaticElementInteractions: hover is the pointer readout of a bar under the slider, which owns the keyboard.
                <g
                  key={column.day}
                  data-day={column.day}
                  data-words={column.words}
                  {...(column.today ? { "data-today": "true" } : {})}
                  onMouseEnter={() => setHovered(index)}
                  onMouseLeave={() => setHovered(null)}
                >
                  <rect
                    x={column.x}
                    y={visibleY}
                    width={column.width}
                    height={visibleHeight}
                    className={
                      column.words < 0
                        ? "fill-error"
                        : column.today
                          ? "fill-primary"
                          : "fill-area-writing"
                    }
                    opacity={column.words === 0 ? 0.55 : 1}
                  />
                  {isFocused && (
                    <rect
                      x={Math.max(0, column.x - 2)}
                      y={0}
                      width={column.width + 4}
                      height={BOX_HEIGHT}
                      fill="none"
                      stroke="var(--color-focus)"
                      strokeWidth={1.5}
                    />
                  )}
                  <rect
                    x={column.x - Math.max(0, (10 - column.width) / 2)}
                    y={0}
                    width={Math.max(column.width, 10)}
                    height={BOX_HEIGHT}
                    fill="transparent"
                  />
                </g>
              );
            })}
          </svg>
          {series.length > 0 && (
            <p className="mt-1 text-right text-meta text-muted">
              {formatDay(series.at(-1)?.date ?? "", { day: "numeric", month: "long" })}
            </p>
          )}
          </div>
        </div>
      </div>
    </section>
  );
}