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
 *
 * The shell rides the shared Dialog (Issue #1397 Task 5): the danger
 * roundel stands leading beside the grouped title and body, the panel
 * keeps its bespoke face byte for byte, and the footer doors keep theirs.
 */
import { useId, useRef } from "react";

import { useTranslation } from "@shell/lib/i18n";
import { Dialog } from "@shell/ui/dialog";
import { Icon } from "@shell/ui/icons";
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
  const cancelRef = useRef<HTMLButtonElement | null>(null);
  const headingId = useId();
  const bodyId = useId();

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
    <Dialog
      heading={
        <>
          <h2 id={headingId} className="text-body font-semibold text-foreground">
            {title}
          </h2>
          <p id={bodyId} className="mt-1 text-meta leading-snug text-muted">
            {body}
          </p>
        </>
      }
      headingId={headingId}
      descriptionId={bodyId}
      badge={
        <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-danger/30 bg-danger/10 text-danger">
          <Icon name="trash" size={17} />
        </span>
      }
      badgePlacement="leading"
      leadingColumnClassName=""
      headerClassName="flex items-start gap-3"
      panelClassName="w-full max-w-sm space-y-3 rounded-[var(--radius-control)] border border-border bg-panel p-4 shadow-overlay [overscroll-behavior:contain]"
      showCloseButton={false}
      closeLabel={t("settings.ai.cancel")}
      role="alertdialog"
      scrimDismiss={false}
      openerId={openerId}
      onClose={onClose}
      initialFocusRef={cancelRef}
    >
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
    </Dialog>
  );
}
