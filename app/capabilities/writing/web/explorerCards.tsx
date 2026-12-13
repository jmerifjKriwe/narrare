/**
 * The explorer column's cards, split out of ExplorerColumn.tsx: the
 * identity, daily-ring and tension cards above the tree, plus the
 * shared class constants.
 */

import type { UseQueryResult } from "@tanstack/react-query";
import type { Activity, Novel, Storyboard } from "@shell/lib/api/client";
import { BookCover } from "@shell/lib/cover/BookCover";
import { formatNumber } from "@shell/lib/format";
import { useTranslation } from "@shell/lib/i18n";
import { Icon } from "@shell/ui/icons";
import { progress } from "./shelf";
import { Bone } from "./ShelfStates";
import { stageTitleKey, tensionCodes, type SceneEntry } from "./workspace";


/** The brand serif, the BookCover pattern: one stack, read from the token. */
export const SERIF = "[font-family:var(--font-serif)]";


/** The shell's focus ring on every control the column offers. */
export const FOCUS =
  "focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus";


/** The draft's card eyebrow. */
const EYEBROW = "text-[10px] font-semibold uppercase tracking-wider text-muted";


/** The ring's circle — the draft's 36-viewBox path, one turn = 100. */
const RING_PATH =
  "M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831";


/** The identity card — the real cover chip, title, author, genre, and
 *  the book-settings door (Task 19 — the draft draws no opener; the
 *  card is the book's identity face, the dialog's natural home). */
export function IdentityCard({ novel, onOpenSettings }: { novel: Novel; onOpenSettings: () => void }) {
  const t = useTranslation();
  return (
    <div
      data-testid="explorer-identity"
      className="flex items-center gap-2.5 rounded-lg border border-border bg-panel p-2.5 shadow-card"
    >
      <BookCover title={novel.title} genre={novel.genre} author={novel.author} size="mini" />
      <div className="min-w-0 flex-1">
        <div className="flex items-center justify-between gap-1">
          <h2
            className={`${SERIF} truncate text-body font-bold tracking-tight text-foreground`}
            title={novel.title}
          >
            {novel.title}
          </h2>
          {novel.author != null && novel.author.trim() !== "" && (
            <span className="shrink-0 text-[10px] text-muted">{novel.author}</span>
          )}
        </div>
        {novel.genre != null && novel.genre.trim() !== "" && (
          <p className="mt-0.5 truncate text-[11px] text-muted" title={novel.genre}>
            {novel.genre}
          </p>
        )}
      </div>
      <button
        type="button"
        id="book-settings-door"
        onClick={onOpenSettings}
        aria-label={t("writing.workspace.identity.settings")}
        title={t("writing.workspace.identity.settings")}
        className={`shrink-0 rounded p-1 text-muted transition-colors hover:bg-surface-container-low hover:text-foreground ${FOCUS}`}
      >
        <Icon name="tune" size={13} />
      </button>
    </div>
  );
}


/** The daily ring — the aggregate's own goal fields, the banner's source.
 *  The setter affordance is LIVE (Task 19, D20): it asks the page, which
 *  opens the goal dialog on the atelier's daily goal. */
export function DailyRing({ activity, onEditGoal }: { activity: UseQueryResult<Activity>; onEditGoal: () => void }) {
  const t = useTranslation();
  const data = activity.data;
  const result = data != null ? progress(data.today_words, data.daily_goal_words) : null;
  return (
    <div data-testid="explorer-ring" className="rounded-lg border border-border bg-panel p-3 shadow-card">
      <div className="mb-2 flex items-center justify-between">
        <span className={EYEBROW}>{t("writing.workspace.ring.title")}</span>
        {/* D20's inline setter affordance — LIVE (Task 19): the goal
            dialog writes the atelier's daily goal. */}
        <button
          type="button"
          id="explorer-goal-door"
          onClick={onEditGoal}
          aria-label={t("writing.workspace.ring.edit")}
          title={t("writing.workspace.ring.edit")}
          className={`rounded p-0.5 text-muted transition-colors hover:text-foreground ${FOCUS}`}
        >
          <Icon name="write" size={12} />
        </button>
      </div>
      {activity.isPending ? (
        <div className="flex items-center gap-3">
          <Bone className="h-11 w-11 rounded-full" />
          <div className="flex-1 space-y-1.5">
            <Bone className="h-4 w-24" />
            <Bone className="h-2.5 w-32" />
          </div>
        </div>
      ) : data == null ? (
        /* The error neutral — the aggregate unreachable is no zero day. */
        <p className="font-mono text-meta text-muted">—</p>
      ) : (
        <div className="flex items-center gap-3">
          <div className="relative flex h-11 w-11 shrink-0 items-center justify-center">
            <svg aria-hidden="true" className="h-11 w-11 -rotate-90" viewBox="0 0 36 36">
              <path
                className="stroke-border"
                strokeWidth={3.5}
                stroke="currentColor"
                fill="none"
                d={RING_PATH}
              />
              {result !== null && (
                <path
                  data-ring-progress
                  className="stroke-primary"
                  strokeDasharray={`${result.percent}, 100`}
                  strokeWidth={3.5}
                  strokeLinecap="round"
                  stroke="currentColor"
                  fill="none"
                  d={RING_PATH}
                />
              )}
            </svg>
            <span className="absolute font-mono text-[11px] font-semibold text-primary">
              {result !== null ? t("writing.shelf.card.percent", { percent: result.percent }) : "—"}
            </span>
          </div>
          <div className="min-w-0">
            {/* The draft's split typography: the day's count bold, the
                goal suffix faint — the catalog owns the suffix's words. */}
            <div className="flex items-baseline font-mono">
              <span className="text-base font-bold tabular-nums text-foreground">
                {formatNumber(data.today_words)}
              </span>
              <span className="text-meta text-muted">
                {data.daily_goal_words != null
                  ? t("writing.workspace.ring.pairSuffix", { goal: data.daily_goal_words })
                  : t("writing.workspace.ring.todaySuffix")}
              </span>
            </div>
            <p className="mt-0.5 text-[10px] text-muted">
              {data.daily_goal_words == null
                ? t("writing.workspace.ring.noGoal")
                : data.goal_met
                  ? t("writing.workspace.ring.met")
                  : t("writing.workspace.ring.remaining", { count: data.goal_remaining })}
            </p>
          </div>
        </div>
      )}
    </div>
  );
}


/** The tension card — the real stage label over the placeholder curve. */
export function TensionCard({
  storyboard,
  entries,
  active,
  activeChapterId,
}: {
  storyboard: UseQueryResult<Storyboard>;
  entries: readonly SceneEntry[];
  active: SceneEntry | null;
  activeChapterId: string | null;
}) {
  const t = useTranslation();
  const stageKey = stageTitleKey(storyboard.data, activeChapterId);
  const codes = tensionCodes(entries, active);
  return (
    <div data-testid="explorer-tension" className="rounded-lg border border-border bg-panel p-3 shadow-card">
      <div className="mb-1.5 flex items-center justify-between">
        <span className={EYEBROW}>{t("writing.workspace.tension.title")}</span>
        <span className={`${SERIF} text-[11px] font-medium text-primary`}>
          {stageKey !== null ? t(stageKey) : "—"}
        </span>
      </div>
      {/* INTERIM #879: the curve is the draft's placeholder geometry — no
          tension data exists on any model. The pulse dot is the drafted
          mark, not a measured position; the real facts are the stage label
          above and the scene codes below. */}
      <div className="relative flex h-9 w-full items-center">
        <svg aria-hidden="true" className="h-8 w-full overflow-visible" viewBox="0 0 240 32" fill="none">
          <line x1="0" y1="28" x2="240" y2="28" className="stroke-border" strokeWidth="1" strokeDasharray="3 3" />
          <path
            d="M 0 26 Q 40 24 80 18 T 150 7 T 200 14 T 240 22"
            className="stroke-outline-variant"
            strokeWidth="1.75"
            strokeLinecap="round"
          />
          <path
            d="M 0 26 Q 40 24 80 18 T 142 8"
            className="stroke-primary"
            strokeWidth="2"
            strokeLinecap="round"
          />
          <circle cx="142" cy="8" r="3.5" className="animate-pulse fill-primary" />
          <circle cx="142" cy="8" r="7" className="stroke-primary" strokeWidth="1" strokeOpacity="0.35" />
        </svg>
      </div>
      {codes.length > 0 && (
        <div className="mt-1 flex justify-between font-mono text-[9.5px] text-muted">
          {codes.map((code) => (
            <span
              key={`${code.chapter}-${code.scene}`}
              className={code.active ? "font-semibold text-primary" : undefined}
            >
              {t("writing.workspace.sceneCode", { chapter: code.chapter, scene: code.scene })}
              {code.active && <span> {t("writing.workspace.tension.activeMark")}</span>}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
