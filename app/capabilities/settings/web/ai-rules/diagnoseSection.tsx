/**
 * The System-Diagnose section (W8 Task 9) — the approved draft's fourth
 * section on the shell's tokens, standing only on what the reads answer:
 *
 * - The driver card speaks the driver read's one word. On `disabled` it is
 *   board 9's off face (`p3-ki-aus`, the PR 3 round's authority): the
 *   warning card „KI ist ausgeschaltet" and the card's own master switch —
 *   the way back the shared confirmation promises (spec §5.6). On `fake` it
 *   is the draft's offline card, true as written; on `configured` it states
 *   exactly what the word means; on `unconfigured` it says no model serves
 *   and links to the provider section — no endpoint is named, nothing
 *   claimed beyond the read. A pending or failed read shows no card at all
 *   (the offline card's own precedent: no answer, no claim).
 * - The switch rides every driver card (the lead ruling R1) and mirrors the
 *   flag, which for a standing read is the driver's own word: `disabled` is
 *   the flag set, every other kind the flag clear. Switching on PATCHes at
 *   once — no confirmation; without a provider the driver refetch brings
 *   the unconfigured face with its link back. Switching off always opens
 *   the shared `AiOffDialog`; only its acknowledged „Weiter" writes. The
 *   switch's write carries no draft face of its own: a refusal appears in
 *   the app's usual notice form (the owner's standing rule of 2026-12-07).
 * - One danger card per model whose newest audit failed: the stored
 *   `last_error_code`, the model's name, and „Erneut testen“ — the real
 *   re-ask, the same write the model card's test face runs. The draft's
 *   static 401/502 examples are faces of these cards, rendered only when a
 *   real failure stands behind them.
 */
import { useEffect, useRef, useState, type RefObject } from "react";

import type { Model } from "@shell/lib/api/client";
import { failureKey } from "@shell/lib/api/errors";
import { useTranslation, type MessageKey } from "@shell/lib/i18n";
import { AiOffDialog } from "@shell/ui/aiOffDialog";
import { Icon } from "@shell/ui/icons";

import { useSetAiDisabled, useTestModel, type WireError } from "../aiRulesQuery";
import { useDriver } from "../driverQuery";
import { FOCUS } from "@shell/ui/card";

/** The board's toggle row: the label with its hint sentence, and the switch
 *  that mirrors the flag. `on` is the flag's truth; the track and the knob
 *  take the board's two states (`p3-ki-aus`, its script's own classes). The
 *  control's ref rides out to the card: a landed toggle re-mounts the row on
 *  the other card branch, and the keyboard comes back to the new switch. */
function MasterSwitchRow({
  labelKey,
  hintKey,
  on,
  busy,
  error,
  controlRef,
  onToggle,
}: {
  labelKey: MessageKey;
  hintKey: MessageKey;
  on: boolean;
  busy: boolean;
  /** The write's refusal — the mutation's own enriched wire error — in the
   *  app's usual notice form: the mapped sentence, standing under the row it
   *  came from. */
  error: WireError | null;
  controlRef: RefObject<HTMLButtonElement | null>;
  onToggle: () => void;
}) {
  const t = useTranslation();
  return (
    <>
      <div className="flex flex-col gap-3 border-t border-rule pt-4 sm:flex-row sm:items-center sm:justify-between">
        <div className="min-w-0">
          <label
            htmlFor="ai-master-switch"
            className="block cursor-pointer text-label font-medium text-foreground"
          >
            {t(labelKey)}
          </label>
          <p className="mt-1 text-meta leading-snug text-muted">{t(hintKey)}</p>
        </div>
        <button
          id="ai-master-switch"
          type="button"
          role="switch"
          data-testid="ai-master-switch"
          ref={controlRef}
          aria-checked={on}
          disabled={busy}
          onClick={onToggle}
          className={`relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border border-border shadow-card transition-colors duration-200 ease-in-out ${on ? "bg-primary" : "bg-surface-variant"} ${busy ? "cursor-wait opacity-60" : ""} ${FOCUS}`}
        >
          <span className="sr-only">{t(labelKey)}</span>
          <span
            aria-hidden="true"
            className={`pointer-events-none inline-block h-5 w-5 translate-x-0 rounded-full border border-border bg-card shadow-card transition-transform duration-200 ease-in-out ${on ? "translate-x-5" : "translate-x-0"}`}
          />
        </button>
      </div>
      {error !== null && (
        <p role="alert" data-testid="ai-master-switch-error" className="text-meta text-danger">
          {t(failureKey(error))}
        </p>
      )}
    </>
  );
}

export function DiagnoseSection({ models }: { models: Model[] }) {
  const t = useTranslation();
  const driver = useDriver();
  const testModel = useTestModel();
  const setAiDisabled = useSetAiDisabled();
  const [confirmOffOpen, setConfirmOffOpen] = useState(false);
  // The toggle's keyboard hand-back: the word the write left behind, held
  // until the driver read answers it. The card swap then re-mounts the
  // switch row, and the focus lands on the new control — a keyboard user
  // keeps their place across the state change (no focus on first mount:
  // only a toggle sets the wait). A refused write clears the wait — nothing
  // moves, so nothing should take the focus.
  const switchControlRef = useRef<HTMLButtonElement | null>(null);
  const [awaitedKind, setAwaitedKind] = useState<string | null>(null);

  function toggleAi(next: boolean) {
    setAwaitedKind(kind ?? null);
    setAiDisabled.mutate({ ai_disabled: next }, { onError: () => setAwaitedKind(null) });
  }

  useEffect(() => {
    if (awaitedKind === null) return;
    const landed = driver.data?.kind;
    if (landed === undefined || landed === awaitedKind) return;
    // The keyboard comes home only if nobody moved while the write was out:
    // after the swap the old switch is unmounted, so "nobody moved" reads as
    // the body holding the focus — any live target is a deliberate move, and
    // a forced restore would interrupt it (the dialog's own hand-back to the
    // old opener died with the swap the same way).
    const owner = document.activeElement;
    if (owner !== null && owner !== document.body) {
      setAwaitedKind(null);
      return;
    }
    switchControlRef.current?.focus();
    setAwaitedKind(null);
  }, [awaitedKind, driver.data?.kind]);

  const failing = models.filter((model) => model.last_error_code !== null);
  const showDriverCard = driver.isSuccess;
  const kind = driver.data?.kind;
  const unconfigured = kind === "unconfigured";
  const disabled = kind === "disabled";
  const warned = unconfigured || disabled;

  return (
    <section id="sektion-diagnose" aria-labelledby="ai-rules-diagnose-heading" className="space-y-4">
      <div className="space-y-0.5">
        <h2 id="ai-rules-diagnose-heading" className="text-title font-semibold text-foreground">
          {t("settings.ai.section.diagnose")}
        </h2>
        <p className="text-meta text-muted">{t("settings.ai.diag.sub")}</p>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        {showDriverCard && disabled && (
          <article
            data-testid="driver-card"
            data-driver-kind="disabled"
            className="rounded-[var(--radius-surface)] border border-border border-t-2 border-t-warning bg-surface-container-low p-6 shadow-card"
          >
            <div className="flex items-start gap-3">
              <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-[var(--radius-control)] bg-secondary-container text-warning">
                <Icon name="warning" size={20} />
              </div>
              <div className="min-w-0 flex-1">
                <h3 className="text-emph font-semibold text-foreground">
                  {t("settings.ai.diag.disabledTitle")}
                </h3>
                <p className="mb-6 text-body leading-relaxed text-muted">
                  {t("settings.ai.diag.disabledBody")}
                </p>
                <MasterSwitchRow
                  labelKey="settings.ai.diag.switchOn"
                  hintKey="settings.ai.diag.switchOnHint"
                  on={false}
                  busy={setAiDisabled.isPending}
                  error={setAiDisabled.error}
                  controlRef={switchControlRef}
                  onToggle={() => toggleAi(false)}
                />
              </div>
            </div>
          </article>
        )}

        {showDriverCard && !disabled && (
          <article
            data-testid="driver-card"
            data-driver-kind={kind}
            className="flex flex-col justify-between space-y-3 rounded-[var(--radius-control)] border border-border bg-card p-4 shadow-card"
          >
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <div
                  className={`flex items-center gap-2 ${warned ? "text-warning" : "text-success"}`}
                >
                  <Icon name={warned ? "warning" : "checkCircle"} size={18} />
                  <span className="text-emph font-semibold">
                    {unconfigured
                      ? t("settings.ai.diag.unconfiguredTitle")
                      : kind === "fake"
                        ? t("settings.ai.diag.fakeTitle")
                        : t("settings.ai.diag.configuredTitle")}
                  </span>
                </div>
                <span
                  aria-hidden="true"
                  className={`h-2 w-2 rounded-full ${warned ? "bg-warning" : "bg-success"}`}
                />
              </div>
              <p className="text-meta leading-relaxed text-muted">
                {unconfigured
                  ? t("settings.ai.diag.unconfiguredBody")
                  : kind === "fake"
                    ? t("settings.ai.diag.fakeBody")
                    : t("settings.ai.diag.configuredBody")}
              </p>
            </div>
            {unconfigured ? (
              <a
                href="#sektion-provider"
                className={`rounded-[var(--radius-sm)] bg-surface px-3 py-1.5 text-center text-meta font-medium text-warning hover:underline ${FOCUS}`}
              >
                {t("settings.ai.section.providers")}
              </a>
            ) : (
              <div className="rounded-[var(--radius-sm)] bg-surface px-3 py-1.5 text-center text-meta font-medium text-success">
                {t("settings.ai.diag.noAction")}
              </div>
            )}
            {/* The master switch rides every state (R1): on here, so the
                one way off is the shared confirmation's. */}
            <MasterSwitchRow
              labelKey="settings.ai.diag.switchOff"
              hintKey="settings.ai.diag.switchOffHint"
              on
              busy={setAiDisabled.isPending}
              error={setAiDisabled.error}
              controlRef={switchControlRef}
              onToggle={() => setConfirmOffOpen(true)}
            />
          </article>
        )}

        {failing.map((model) => (
          <article
            key={model.id}
            data-testid="diagnose-error-card"
            className="flex flex-col justify-between space-y-3 rounded-[var(--radius-control)] border border-border bg-card p-4 shadow-card"
          >
            <div className="space-y-2">
              <div className="flex items-center gap-2 text-danger">
                <Icon name="warning" size={18} />
                <span className="text-emph font-semibold">
                  {t("settings.ai.diag.errorTitle", { code: model.last_error_code ?? "" })}
                </span>
              </div>
              <p className="text-meta leading-relaxed text-muted">{t("settings.ai.diag.errorBody")}</p>
              <p className="font-mono text-eyebrow text-muted">
                {model.name} · {t("settings.ai.models.via", { provider: model.provider_name })}
              </p>
            </div>
            <button
              type="button"
              disabled={testModel.isPending}
              onClick={() => testModel.mutate({ id: model.id })}
              className={`w-full rounded-[var(--radius-sm)] bg-soft py-1.5 text-label text-foreground transition-colors hover:bg-surface-container-high ${FOCUS} ${testModel.isPending ? "cursor-wait opacity-60" : ""}`}
            >
              {t("settings.ai.diag.retest")}
            </button>
          </article>
        ))}
      </div>

      {/* The one way off: the shared confirmation (board 8's text), whose
          acknowledged „Weiter" is the only door to the off write. */}
      {confirmOffOpen && (
        <AiOffDialog
          openerId="ai-master-switch"
          onClose={() => setConfirmOffOpen(false)}
          onContinue={() => {
            setConfirmOffOpen(false);
            toggleAi(true);
          }}
        />
      )}
    </section>
  );
}
