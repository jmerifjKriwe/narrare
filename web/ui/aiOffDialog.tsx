/**
 * The „without AI" confirmation — the one text the two off-switches share
 * (spec §5.6, board 8 of the `narrare-connection-step` round): the wizard's
 * „Ohne KI fortfahren" link opens it here, the AI-rules diagnose card's
 * switch opens it later. The texts ride the shared catalogs (`app.aiOff.*`),
 * not a capability's — the component lives in the shell's own tree for the
 * same reason. One acknowledging checkbox gates „Weiter"; „Zurück" is the
 * safe answer it opens with. The panel keeps the shell dialog's a11y
 * contract (the DeleteConfirmDialog pattern): focus lands inside and returns
 * to the opener on close, the keyboard is trapped, Escape answers the same
 * cancel the button does, and the scrim does not dismiss — a press outside
 * the question is not an answer.
 */
import { useEffect, useId, useRef, useState } from "react";

import { useTranslation } from "@shell/lib/i18n";
import { Icon } from "@shell/ui/icons";
import { useModalKeys } from "@shell/ui/modalKeys";

const FOCUS =
  "focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus";

const SERIF = "[font-family:var(--font-serif)]";

const SECONDARY = `inline-flex items-center justify-center rounded-lg border border-border bg-card px-3 py-1.5 text-label font-medium text-foreground transition-colors hover:bg-surface-container ${FOCUS}`;

const PRIMARY = `inline-flex items-center justify-center rounded-lg bg-primary px-4 py-1.5 text-label font-semibold text-primary-foreground shadow-sm transition-colors hover:opacity-95 ${FOCUS}`;

export function AiOffDialog({
  openerId,
  onClose,
  onContinue,
}: {
  /** The element to hand the focus back to on close — the control that
   *  opened the question (the wizard's link, the diagnose card's switch). */
  openerId: string;
  onClose: () => void;
  /** The acknowledged way out; the dialog closes itself first. */
  onContinue: () => void;
}) {
  const t = useTranslation();
  const panelRef = useRef<HTMLDivElement | null>(null);
  const backRef = useRef<HTMLButtonElement | null>(null);
  const headingId = useId();
  const [acknowledged, setAcknowledged] = useState(false);

  // Focus lands on the safe answer; every close returns it to the opener.
  useEffect(() => {
    backRef.current?.focus();
    return () => {
      document.getElementById(openerId)?.focus();
    };
  }, [openerId]);

  useModalKeys(panelRef, onClose);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4 backdrop-blur-[1px]">
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={headingId}
        className="w-full max-w-lg space-y-4 rounded-xl border border-border bg-card p-6 shadow-overlay"
      >
        <h2
          id={headingId}
          className={`${SERIF} text-title font-semibold tracking-tight text-foreground`}
        >
          {t("app.aiOff.title")}
        </h2>
        <p className="text-body leading-relaxed text-foreground">{t("app.aiOff.warning")}</p>
        <div className="flex items-start gap-2.5 rounded-lg border border-border bg-surface-container-low p-3">
          <span className="mt-0.5 shrink-0 text-primary">
            <Icon name="tune" size={16} />
          </span>
          <span className="text-body text-muted">{t("app.aiOff.wayBack")}</span>
        </div>
        <label className="flex cursor-pointer select-none items-start gap-2.5">
          <input
            type="checkbox"
            data-testid="ai-off-acknowledge"
            checked={acknowledged}
            onChange={(event) => setAcknowledged(event.target.checked)}
            className={`mt-0.5 h-4 w-4 accent-primary ${FOCUS}`}
          />
          <span className="text-label text-foreground">{t("app.aiOff.acknowledge")}</span>
        </label>
        <div className="flex items-start justify-between gap-3 border-t border-rule pt-4">
          <button
            type="button"
            ref={backRef}
            onClick={onClose}
            className={SECONDARY}
          >
            {t("app.aiOff.back")}
          </button>
          <div className="flex flex-col items-end gap-1.5">
            <button
              type="button"
              data-testid="ai-off-continue"
              disabled={!acknowledged}
              onClick={onContinue}
              className={`${PRIMARY} ${!acknowledged ? "cursor-not-allowed opacity-50" : ""}`}
            >
              {t("app.aiOff.continue")}
            </button>
            <span className="text-meta text-muted">{t("app.aiOff.continueHint")}</span>
          </div>
        </div>
      </div>
    </div>
  );
}
