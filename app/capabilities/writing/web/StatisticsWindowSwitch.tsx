import { useTranslation, type MessageKey } from "@shell/lib/i18n";

import type { WindowDays } from "./statistics";
import { WINDOWS } from "./statistics";

const WINDOW_LABELS: Record<WindowDays, MessageKey> = {
  7: "writing.statistics.window.7",
  30: "writing.statistics.window.30",
  90: "writing.statistics.window.90",
  365: "writing.statistics.window.365",
};

/** The window switch: four buttons, one group, the active window pressed.
 *  On a phone the group wraps to two by two, every button fully readable. */
export function StatisticsWindowSwitch({
  days,
  onPick,
}: {
  days: WindowDays;
  onPick: (days: WindowDays) => void;
}) {
  const t = useTranslation();
  return (
    <div
      role="group"
      aria-label={t("writing.statistics.window.label")}
      className="grid grid-cols-2 gap-1 rounded-[var(--radius-control)] border border-border bg-surface-container-lowest p-1 sm:flex"
    >
      {WINDOWS.map((window) => {
        const active = window === days;
        return (
          <button
            key={window}
            type="button"
            aria-pressed={active}
            onClick={() => onPick(window)}
            className={`rounded-[var(--radius-control)] px-3 py-1.5 text-label transition-colors focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus ${
              active
                ? "bg-surface-container-high font-semibold text-foreground"
                : "text-muted hover:text-foreground"
            }`}
          >
            {t(WINDOW_LABELS[window])}
          </button>
        );
      })}
    </div>
  );
}