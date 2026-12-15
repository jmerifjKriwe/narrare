/**
 * The Updates section (Task 3): the interval between the app's update checks,
 * in the settings page's own geometry. One field after the two dirty forms —
 * deliberately not a third form: the save stands only while the answer
 * is valid (the kernel constants' bounds) and differs from the stored one, the
 * saved line answers on success, and a refusal keeps the answer beside its
 * retry.
 *
 * The write is the settings page's own PATCH through `useUpdateSettings`
 * (the locale always carried), read from the strict read's cache at click
 * time — the language contract's own seam, so a choice that landed moments
 * earlier is never reverted by a rendered answer (#933).
 */
import { useState } from "react";

import { useTranslation } from "@shell/lib/i18n";
import { queryClient } from "@shell/lib/query";
import { useUpdateSettings } from "./settingsQuery";

import {
  UPDATE_INTERVAL_DEFAULT,
  UPDATE_INTERVAL_MAX,
  UPDATE_INTERVAL_MIN,
} from "./updateInterval";
import { Button } from "@shell/ui/button";
import { FOCUS, SERIF } from "@shell/ui/card";
import { FieldShell, inputFace } from "@shell/ui/input";

/** The row's answers this section reads. */
type UpdatesRow = {
  locale: string | null;
  update_check_interval_days: number | null;
};

/** A typed interval: a whole number inside the bounds, or the refusal. */
function parseUpdateInterval(raw: string): number | "invalid" {
  const trimmed = raw.trim();
  if (!/^\d+$/.test(trimmed)) return "invalid";
  const value = Number(trimmed);
  if (
    !Number.isSafeInteger(value) ||
    value < UPDATE_INTERVAL_MIN ||
    value > UPDATE_INTERVAL_MAX
  ) {
    return "invalid";
  }
  return value;
}

export function UpdatesSection({
  row,
  rowVersion,
}: {
  row: UpdatesRow;
  rowVersion?: number;
}) {
  const t = useTranslation();
  const updateSettings = useUpdateSettings();

  // The stored answer: the column's own value, the product default when the
  // row carries none. The typed answer is local state beside it. When another
  // writer moves the row, the stored value or its read version changes and the
  // local state must reconcile, or the field keeps a stale value with no way
  // to save (#961).
  const stored = row.update_check_interval_days ?? UPDATE_INTERVAL_DEFAULT;
  const [prevStored, setPrevStored] = useState(stored);
  const [prevRowVersion, setPrevRowVersion] = useState(rowVersion);
  const [prevLocale, setPrevLocale] = useState(row.locale);
  const [raw, setRaw] = useState(String(stored));
  const [saved, setSaved] = useState(false);
  // The answer the server accepted: until the row's refetch catches up (or a
  // newer value is accepted), it is no change — an identical second PATCH
  // cannot fire in the window where the rendered row is still pre-write.
  const [lastSaved, setLastSaved] = useState<number | null>(null);
  const [error, setError] = useState<Error | null>(null);

  const rowVersionChanged = rowVersion !== prevRowVersion;
  const settingsFetchStatus = queryClient.getQueryState(["settings", "read"])?.fetchStatus;
  const localeOnlyPatch =
    rowVersionChanged && stored === prevStored && row.locale !== prevLocale;
  const localCachePatch = localeOnlyPatch && settingsFetchStatus === "fetching";
  const staleLastSavedLock =
    rowVersionChanged &&
    !localCachePatch &&
    lastSaved !== null &&
    lastSaved !== stored;
  if (stored !== prevStored || staleLastSavedLock) {
    const ownSaveCaughtUp = stored === lastSaved;
    setPrevStored(stored);
    setPrevRowVersion(rowVersion);
    setPrevLocale(row.locale);
    setLastSaved(null);
    if (!ownSaveCaughtUp) {
      // Another writer moved the row: reset the stale answer, but keep a
      // typed-but-unsaved draft so an in-flight external refetch does not
      // erase the user's edit.
      const current = parseUpdateInterval(raw);
      const dirtyDraft =
        current === "invalid"
          ? raw.trim() !== String(prevStored)
          : current !== prevStored && current !== lastSaved;
      if (!dirtyDraft) setRaw(String(stored));
      setSaved(false);
      setError(null);
    }
    // Own save caught up: the invalidated read returned the value we just
    // saved, so keep raw/saved/error as the user left them.
  } else if (rowVersionChanged) {
    setPrevRowVersion(rowVersion);
    setPrevLocale(row.locale);
  }

  const interval = parseUpdateInterval(raw);
  const valid = interval !== "invalid";
  const dirty = valid && interval !== stored && interval !== lastSaved;
  const busy = updateSettings.isPending;

  /** The one save: the settings PATCH, the locale carried from the strict
   *  read's cache at click time (the language contract's seam). */
  function save() {
    if (interval === "invalid" || interval === stored || interval === lastSaved) return;
    setSaved(false);
    setError(null);
    const fresh = queryClient.getQueryData<{ locale: string | null }>(["settings", "read"]);
    updateSettings.mutate(
      { locale: fresh === undefined ? row.locale : fresh.locale, update_check_interval_days: interval },
      {
        onSuccess: () => {
          setRaw(String(interval));
          setLastSaved(interval);
          setSaved(true);
        },
        onError: (cause) => setError(cause),
      },
    );
  }

  return (
    <section aria-labelledby="settings-updates-heading" className="space-y-6 pt-2">
      <div className="border-b border-border pb-2.5">
        <h2 id="settings-updates-heading" className={`${SERIF} text-title font-normal text-foreground`}>
          {t("settings.update.heading")}
        </h2>
        <p className="mt-0.5 text-meta text-muted">{t("settings.update.sub")}</p>
      </div>

      <form
        onSubmit={(event) => {
          event.preventDefault();
          save();
        }}
        className="space-y-6 rounded-[var(--radius-control)] border border-border bg-card p-6 shadow-card"
      >
        <div className="space-y-1.5">
          <div className="flex items-center justify-between">
            <label
              htmlFor="settings-update-interval"
              className="block text-eyebrow font-semibold uppercase tracking-wider text-foreground"
            >
              {t("settings.update.label")}
            </label>
            <span className="text-eyebrow text-muted">
              {t("settings.update.meta", {
                min: UPDATE_INTERVAL_MIN,
                max: UPDATE_INTERVAL_MAX,
              })}
            </span>
          </div>
          <FieldShell
            id="settings-update-interval"
            hint={t("settings.update.hint")}
            {...(valid
              ? {}
              : {
                  error: t("settings.update.invalid", {
                    min: UPDATE_INTERVAL_MIN,
                    max: UPDATE_INTERVAL_MAX,
                  }),
                })}
          >
            {(wire) => (
              <div className="relative w-48">
                <input
                  id={wire.id}
                  name="update_check_interval_days"
                  type="number"
                  inputMode="numeric"
                  min={UPDATE_INTERVAL_MIN}
                  max={UPDATE_INTERVAL_MAX}
                  step={1}
                  value={raw}
                  aria-describedby={wire.describedBy}
                  aria-invalid={wire.invalid}
                  onChange={(event) => {
                    setRaw(event.target.value);
                    setSaved(false);
                    setError(null);
                  }}
                  className={`${inputFace} h-9 ${wire.invalid ? "border-danger" : "border-border"} ${FOCUS} pr-14 tabular-nums`}
                />
                <span className="pointer-events-none absolute inset-y-0 right-3 flex items-center text-meta text-muted">
                  {t("settings.update.unit")}
                </span>
              </div>
            )}
          </FieldShell>
        </div>

        {/* The saved line: the write landed, the row holds this answer. */}
        {saved && (
          <p role="status" className="text-meta text-primary">
            {t("settings.update.saved")}
          </p>
        )}

        {/* The refusal face: the answer stays, the retry re-runs the ask. */}
        {error !== null && (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-2 rounded-[var(--radius-sm)] border border-danger/40 bg-panel px-3 py-2"
          >
            <p className="text-meta text-danger">{t("settings.update.error")}</p>
            <button
              type="button"
              disabled={busy}
              onClick={save}
              className={`rounded-[var(--radius-sm)] border border-border bg-surface-container-low px-3 py-1.5 text-meta font-medium text-foreground transition-colors hover:bg-surface-container ${FOCUS} ${busy ? "cursor-not-allowed opacity-50" : ""}`}
            >
              {t("settings.retry")}
            </button>
          </div>
        )}

        <div className="flex justify-end border-t border-rule pt-4">
          {/* Task 6 (§3(a)): shared Button primary at sm — bespoke 33.04px
              (text-meta 17.04 + py-2 16) -> 32px; gating unchanged. */}
          <Button
            type="submit"
            variant="primary"
            size="sm"
            busy={busy}
            busyLabel={t("settings.update.saving")}
            disabled={!dirty || busy}
          >
            {t("settings.update.save")}
          </Button>
        </div>
      </form>
    </section>
  );
}
