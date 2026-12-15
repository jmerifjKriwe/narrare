/**
 * The destructive write's confirmation (#1014) — the calm the provider and
 * model cards owe before a delete leaves the surface. The dialog names the
 * object and the consequence the wire will carry out, opens with the safe
 * answer focused, traps the keyboard inside the panel, and answers Escape
 * with the same cancel the button does. The scrim does not dismiss: a press
 * outside the question is not an answer.
 *
 * The section that owns the write keeps the mutation and its refusal faces;
 * this panel only asks. Closing returns the focus to the card's own remove
 * button, so a keyboard reader never lands back at the top of the page.
 */
import { useEffect, useId, useRef } from "react";

import { useTranslation } from "@shell/lib/i18n";
import { Icon } from "@shell/ui/icons";
import { useModalKeys } from "@shell/ui/modalKeys";
import { FOCUS } from "@shell/ui/card";

export function DeleteConfirmDialog({
  kind,
  name,
  openerId,
  onClose,
  onConfirm,
}: {
  kind: "provider" | "model" | "profile";
  name: string;
  openerId: string;
  onClose: () => void;
  onConfirm: () => void;
}) {
  const t = useTranslation();
  const panelRef = useRef<HTMLDivElement | null>(null);
  const cancelRef = useRef<HTMLButtonElement | null>(null);
  const headingId = useId();
  const bodyId = useId();

  // Focus lands on the safe answer; every close returns it to the opener.
  useEffect(() => {
    cancelRef.current?.focus();
    return () => {
      document.getElementById(openerId)?.focus();
    };
  }, [openerId]);

  useModalKeys(panelRef, onClose);

  const title = t(
    kind === "provider"
      ? "settings.ai.provider.deleteTitle"
      : kind === "model"
        ? "settings.ai.models.deleteTitle"
        : "settings.ai.embedding.profiles.deleteTitle",
  );
  const body = t(
    kind === "provider"
      ? "settings.ai.provider.deleteBody"
      : kind === "model"
        ? "settings.ai.models.deleteBody"
        : "settings.ai.embedding.profiles.deleteBody",
    { name },
  );

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4 backdrop-blur-[1px] [overscroll-behavior:contain]">
      <div
        ref={panelRef}
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={headingId}
        aria-describedby={bodyId}
        className="w-full max-w-sm space-y-3 rounded-[var(--radius-control)] border border-border bg-panel p-4 shadow-overlay [overscroll-behavior:contain]"
      >
        <div className="flex items-start gap-3">
          <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-danger/30 bg-danger/10 text-danger">
            <Icon name="trash" size={17} />
          </span>
          <div>
            <h2 id={headingId} className="text-body font-semibold text-foreground">
              {title}
            </h2>
            <p id={bodyId} className="mt-1 text-meta leading-snug text-muted">
              {body}
            </p>
          </div>
        </div>
        <div className="flex items-center justify-end gap-2 pt-1">
          <button
            type="button"
            ref={cancelRef}
            onClick={onClose}
            className={`rounded-[var(--radius-control)] bg-primary px-3 py-1.5 text-meta font-medium text-primary-foreground shadow-card transition-[opacity,background-color] hover:opacity-95 ${FOCUS}`}
          >
            {t("settings.ai.cancel")}
          </button>
          <button
            type="button"
            onClick={onConfirm}
            className={`inline-flex items-center gap-1.5 rounded-[var(--radius-control)] border border-danger/40 px-2.5 py-1.5 text-meta font-medium text-danger transition-colors hover:bg-danger/10 ${FOCUS}`}
          >
            {t("settings.ai.deleteConfirm")}
          </button>
        </div>
      </div>
    </div>
  );
}
