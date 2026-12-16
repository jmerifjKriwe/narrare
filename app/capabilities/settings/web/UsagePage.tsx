/**
 * The Usage surface (contract 2.8) — the settings area's cost view: the
 * model-call audit summed per task and per model for a selectable period,
 * under the hub
 * chrome (SettingsHub). Recorded money as recorded: the cost column sums
 * priced calls only, the unpriced count stands beside every figure, and a
 * priced-at-zero call (fake/local) shows a real zero — never an estimate.
 *
 * Honest states: the loading line while the strict read stands, the error
 * face with its retry only for a read that failed with nothing to show
 * (never dressed-up nulls), and the empty period's own text. A failed
 * background refetch keeps the standing table on the data it retained.
 */
import { useState } from "react";

import { SettingsHub } from "@shell/components/SettingsHub";
import { formatNumber } from "@shell/lib/format";
import { useTranslation, type MessageKey } from "@shell/lib/i18n";
import { usePageTitle } from "@shell/lib/pageTitle";
import { FOCUS, SERIF } from "@shell/ui/card";

import { useUsageQuery, type UsageDaysFilter, type UsageSummary } from "./usageQuery";

const PERIODS: UsageDaysFilter[] = [7, 30, 90, 0];

const PERIOD_LABELS: Record<UsageDaysFilter, MessageKey> = {
  7: "settings.usage.last7",
  30: "settings.usage.last30",
  90: "settings.usage.last90",
  0: "settings.usage.allTime",
};

/** A token figure: NULL (no counted call reported it) renders as the dash,
 *  never as an invented zero. */
const tokens = (value: number | null): string => (value === null ? "—" : formatNumber(value));

/** Recorded USD: NULL renders as the dash; a real zero (priced-at-zero
 *  calls) renders as the figure it is. */
const cost = (value: number | null): string =>
  value === null
    ? "—"
    : formatNumber(value, { minimumFractionDigits: 2, maximumFractionDigits: 6 });

function UsageTable({ data }: { data: UsageSummary }) {
  const t = useTranslation();
  const { totals } = data;
  return (
    <>
      <section aria-labelledby="usage-by-task-heading" className="space-y-3">
        <h2
          id="usage-by-task-heading"
          className={`${SERIF} text-title font-normal text-foreground`}
        >
          {t("settings.usage.byTask")}
        </h2>
        <div
          tabIndex={0}
          className="overflow-x-auto rounded-[var(--radius-surface)] border border-border bg-surface-container-lowest"
        >
          <table className="w-full border-collapse text-body">
            <caption className="sr-only">{t("settings.usage.byTask")}</caption>
            <thead>
              <tr className="border-b border-border text-left text-meta text-muted">
                <th scope="col" className="px-4 py-3 font-medium">
                  {t("settings.usage.task")}
                </th>
                <th scope="col" className="px-4 py-3 font-medium">
                  {t("settings.usage.calls")}
                </th>
                <th scope="col" className="px-4 py-3 font-medium">
                  {t("settings.usage.errors")}
                </th>
                <th scope="col" className="px-4 py-3 font-medium">
                  {t("settings.usage.inputTokens")}
                </th>
                <th scope="col" className="px-4 py-3 font-medium">
                  {t("settings.usage.outputTokens")}
                </th>
                <th scope="col" className="px-4 py-3 font-medium">
                  {t("settings.usage.cost")}
                </th>
                <th scope="col" className="px-4 py-3 font-medium">
                  {t("settings.usage.unpriced")}
                </th>
              </tr>
            </thead>
            <tbody>
              {data.by_task.map((row) => (
                <tr
                  key={row.task_key}
                  data-testid="usage-task-row"
                  data-task-key={row.task_key}
                  className="border-b border-border/60"
                >
                  <th scope="row" className="px-4 py-3 text-left font-semibold text-foreground">
                    {row.task_key}
                  </th>
                  <td className="px-4 py-3 tabular-nums">{formatNumber(row.calls)}</td>
                  <td className="px-4 py-3 tabular-nums">{formatNumber(row.errors)}</td>
                  <td className="px-4 py-3 tabular-nums">{tokens(row.input_tokens)}</td>
                  <td className="px-4 py-3 tabular-nums">{tokens(row.output_tokens)}</td>
                  <td className="px-4 py-3 tabular-nums">{cost(row.cost_usd)}</td>
                  <td className="px-4 py-3 tabular-nums">{formatNumber(row.unpriced_calls)}</td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr data-testid="usage-total-row" className="font-semibold text-foreground">
                <th scope="row" className="px-4 py-3 text-left">
                  {t("settings.usage.total")}
                </th>
                <td className="px-4 py-3 tabular-nums">{formatNumber(totals.calls)}</td>
                <td className="px-4 py-3 tabular-nums">{formatNumber(totals.errors)}</td>
                <td className="px-4 py-3 tabular-nums">{tokens(totals.input_tokens)}</td>
                <td className="px-4 py-3 tabular-nums">{tokens(totals.output_tokens)}</td>
                <td className="px-4 py-3 tabular-nums">{cost(totals.cost_usd)}</td>
                <td className="px-4 py-3 tabular-nums">{formatNumber(totals.unpriced_calls)}</td>
              </tr>
            </tfoot>
          </table>
        </div>
      </section>

      <section aria-labelledby="usage-by-model-heading" className="space-y-3">
        <h2
          id="usage-by-model-heading"
          className={`${SERIF} text-title font-normal text-foreground`}
        >
          {t("settings.usage.byModel")}
        </h2>
        <div
          tabIndex={0}
          className="overflow-x-auto rounded-[var(--radius-surface)] border border-border bg-surface-container-lowest"
        >
          <table className="w-full border-collapse text-body">
            <caption className="sr-only">{t("settings.usage.byModel")}</caption>
            <thead>
              <tr className="border-b border-border text-left text-meta text-muted">
                <th scope="col" className="px-4 py-3 font-medium">
                  {t("settings.usage.model")}
                </th>
                <th scope="col" className="px-4 py-3 font-medium">
                  {t("settings.usage.provider")}
                </th>
                <th scope="col" className="px-4 py-3 font-medium">
                  {t("settings.usage.calls")}
                </th>
                <th scope="col" className="px-4 py-3 font-medium">
                  {t("settings.usage.errors")}
                </th>
                <th scope="col" className="px-4 py-3 font-medium">
                  {t("settings.usage.inputTokens")}
                </th>
                <th scope="col" className="px-4 py-3 font-medium">
                  {t("settings.usage.outputTokens")}
                </th>
                <th scope="col" className="px-4 py-3 font-medium">
                  {t("settings.usage.cost")}
                </th>
                <th scope="col" className="px-4 py-3 font-medium">
                  {t("settings.usage.unpriced")}
                </th>
              </tr>
            </thead>
            <tbody>
              {data.by_model.map((row) => (
                <tr
                  key={`${row.provider_kind}:${row.model}`}
                  data-testid="usage-model-row"
                  data-model={row.model}
                  data-provider-kind={row.provider_kind}
                  className="border-b border-border/60"
                >
                  <th scope="row" className="px-4 py-3 text-left font-semibold text-foreground">
                    {row.model}
                  </th>
                  <td className="px-4 py-3">{row.provider_kind}</td>
                  <td className="px-4 py-3 tabular-nums">{formatNumber(row.calls)}</td>
                  <td className="px-4 py-3 tabular-nums">{formatNumber(row.errors)}</td>
                  <td className="px-4 py-3 tabular-nums">{tokens(row.input_tokens)}</td>
                  <td className="px-4 py-3 tabular-nums">{tokens(row.output_tokens)}</td>
                  <td className="px-4 py-3 tabular-nums">{cost(row.cost_usd)}</td>
                  <td className="px-4 py-3 tabular-nums">{formatNumber(row.unpriced_calls)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="text-meta text-muted">{t("settings.usage.costNote")}</p>
      </section>
    </>
  );
}

export function UsagePage() {
  const t = useTranslation();
  usePageTitle(t("settings.usage"));
  const [days, setDays] = useState<UsageDaysFilter>(30);
  const query = useUsageQuery(days);
  const data = query.data;

  return (
    <div
      id="main-content"
      data-testid="usage-page"
      aria-busy={query.isPending}
      className="h-full overflow-y-auto"
    >
      <div className="mx-auto max-w-5xl space-y-8 px-8 py-10 pb-24">
        <SettingsHub />

        <section className="flex flex-col justify-between gap-4 lg:flex-row lg:items-end">
          <h1 className={`${SERIF} text-3xl font-semibold tracking-tight text-foreground`}>
            {t("settings.usage")}
          </h1>
          <div
            role="group"
            aria-label={t("settings.usage.period")}
            className="grid grid-cols-2 gap-1 rounded-[var(--radius-control)] border border-border bg-surface-container-lowest p-1 sm:flex"
          >
            {PERIODS.map((period) => {
              const active = period === days;
              return (
                <button
                  key={period}
                  type="button"
                  data-testid={`usage-period-${period}`}
                  aria-pressed={active}
                  onClick={() => setDays(period)}
                  className={`rounded-[var(--radius-control)] px-3 py-1.5 text-label transition-colors ${FOCUS} ${
                    active
                      ? "bg-surface-container-high font-semibold text-foreground"
                      : "text-muted hover:text-foreground"
                  }`}
                >
                  {t(PERIOD_LABELS[period])}
                </button>
              );
            })}
          </div>
        </section>

        {query.isPending ? (
          <div className="space-y-6" role="status">
            <p className="text-body text-muted">{t("settings.usage.loading")}</p>
            <div aria-hidden="true" className="space-y-3">
              <div className="h-10 w-72 animate-pulse rounded-[var(--radius-sm)] bg-soft" />
              <div className="h-48 animate-pulse rounded-[var(--radius-sm)] bg-soft" />
            </div>
          </div>
        ) : query.isError && data === undefined ? (
          <div className="flex justify-center p-6">
            <div
              role="alert"
              className="space-y-2 rounded-[var(--radius-control)] border border-danger/40 bg-panel p-5 text-center"
            >
              <p className="text-body text-danger">{t("settings.usage.error")}</p>
              <button
                type="button"
                onClick={() => void query.refetch()}
                className={`rounded-[var(--radius-sm)] border border-border bg-surface-container-low px-3 py-1.5 text-meta font-medium text-foreground transition-colors hover:bg-surface-container ${FOCUS}`}
              >
                {t("settings.retry")}
              </button>
            </div>
          </div>
        ) : data !== undefined ? (
          data.by_task.length === 0 && data.by_model.length === 0 ? (
            <p className="rounded-[var(--radius-surface)] border border-border bg-surface-container-lowest px-4 py-6 text-body text-muted">
              {t("settings.usage.empty")}
            </p>
          ) : (
            <UsageTable data={data} />
          )
        ) : null}
      </div>
    </div>
  );
}
