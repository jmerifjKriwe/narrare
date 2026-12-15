/**
 * The entity CRUD dialogs, split out of crudDialogs.tsx: edit and delete
 * over the dialog primitives.
 */

import { useId, useRef, useState } from "react";
import type { Entity } from "@shell/lib/api/client";
import { useTranslation } from "@shell/lib/i18n";
import { useDeleteEntity, useUpdateEntity } from "./knowledgeQuery";
import { useEscapeRefusal } from "@shell/ui/modalKeys";
import { TYPE_KEYS, entityTypeLabel } from "./entityTypes";
import {
  CONFIRM_PANEL,
  FORM_PANEL,
  NAME_MAX,
  SERIF,
  ConfirmBadge,
  ConfirmFooter,
  ErrorLine,
  FormFooter,
  FormHeader,
  LabelledInput,
  LabelledSelect,
  LabelledTextarea,
  Modal,
} from "./dialogPrimitives";

// --- The entity edit -------------------------------------------------------

export function EditEntityDialog({
  entity,
  openerId,
  onClose,
}: {
  entity: Entity;
  openerId: string;
  onClose: () => void;
}) {
  const t = useTranslation();
  const [name, setName] = useState(entity.name);
  const [type, setType] = useState(entity.type);
  const [content, setContent] = useState(entity.content);
  const [attempted, setAttempted] = useState(false);
  const [error, setError] = useState(false);
  const update = useUpdateEntity(entity.novel_id);
  const busy = update.isPending;
  const dirty = name !== entity.name || type !== entity.type || content !== entity.content;
  // The edit's Escape hold (#1024): while a write runs or answers stand
  // unsaved, the key speaks the reason instead of holding silently.
  const escapeRefusal = useEscapeRefusal(busy, dirty);

  const nameRef = useRef<HTMLInputElement | null>(null);
  const headingId = useId();

  function save() {
    setError(false);
    setAttempted(true);
    const trimmed = name.trim();
    if (trimmed === "") return;
    update.mutate(
      {
        entityId: entity.id,
        changes: { name: trimmed, type, content: content.trim() === "" ? null : content },
      },
      { onSuccess: onClose, onError: () => setError(true) },
    );
  }

  return (
    <Modal
      openerId={openerId}
      role="dialog"
      headingId={headingId}
      onDismiss={() => {
        if (!busy && !dirty) onClose();
      }}
      {...(escapeRefusal !== undefined ? { refusal: escapeRefusal } : {})}
      scrimDismiss
      focusRef={nameRef}
      panelClassName={FORM_PANEL}
    >
      <FormHeader headingId={headingId} title={t("knowledge.crud.editEntityTitle")} busy={busy} dirty={dirty} onClose={onClose} />
      <LabelledInput
        label={t("knowledge.crud.nameLabel")}
        value={name}
        onChange={setName}
        inputRef={nameRef}
        maxLength={NAME_MAX}
        {...(attempted && name.trim() === "" ? { error: t("knowledge.crud.nameRequired") } : {})}
      />
      <LabelledSelect label={t("knowledge.crud.typeLabel")} value={type} onChange={setType}>
        {Object.keys(TYPE_KEYS).map((key) => (
          <option key={key} value={key}>
            {entityTypeLabel(t, key)}
          </option>
        ))}
      </LabelledSelect>
      {entity.type === "character" && type !== "character" && (
        <p className="text-meta leading-snug text-danger">{t("knowledge.crud.editRetypeVoiceNote")}</p>
      )}
      <LabelledTextarea label={t("knowledge.crud.descriptionLabel")} value={content} onChange={setContent} />
      {error && <ErrorLine message={t("knowledge.crud.error")} onRetry={save} />}
      <FormFooter busy={busy} onClose={onClose} onSave={save} />
    </Modal>
  );
}

// --- The entity delete -----------------------------------------------------

export function DeleteEntityDialog({
  entity,
  relationCount,
  openerId,
  onClose,
  onDeleted,
  fallbackFocusId = "entity-dossier",
}: {
  entity: Entity;
  relationCount: number;
  openerId: string;
  onClose: () => void;
  /** The write landed: the home folds the dossier before the dialog closes. */
  onDeleted?: () => void;
  /** The container that survives the delete, for focus when the opener goes. */
  fallbackFocusId?: string;
}) {
  const t = useTranslation();
  const [error, setError] = useState(false);
  const remove = useDeleteEntity(entity.novel_id);
  const busy = remove.isPending;
  // A running write outranks Escape with its own sentence (#1024).
  const escapeRefusal = useEscapeRefusal(busy, false);

  const cancelRef = useRef<HTMLButtonElement | null>(null);
  const retiredRef = useRef(false);
  const headingId = useId();
  const bodyId = useId();

  function confirm() {
    setError(false);
    remove.mutate(entity.id, {
      onSuccess: () => {
        retiredRef.current = true;
        onDeleted?.();
        onClose();
      },
      onError: () => setError(true),
    });
  }

  return (
    <Modal
      openerId={openerId}
      role="alertdialog"
      headingId={headingId}
      bodyId={bodyId}
      onDismiss={() => {
        if (!busy) onClose();
      }}
      {...(escapeRefusal !== undefined ? { refusal: escapeRefusal } : {})}
      scrimDismiss={false}
      focusRef={cancelRef}
      panelClassName={CONFIRM_PANEL}
      survivorFocusId={fallbackFocusId}
      retiredRef={retiredRef}
    >
      <ConfirmBadge icon="trash" />
      <div>
        <h2 id={headingId} className={`${SERIF} text-body font-semibold text-foreground`}>
          {t("knowledge.crud.deleteEntityTitle")}
        </h2>
        <p id={bodyId} className="mt-0.5 text-meta leading-snug text-muted">
          {t(
            entity.type === "character"
              ? "knowledge.crud.deleteEntityBodyWithProfile"
              : "knowledge.crud.deleteEntityBody",
            { name: entity.name, count: relationCount },
          )}
        </p>
      </div>
      {error && <ErrorLine message={t("knowledge.crud.deleteError")} onRetry={confirm} />}
      <ConfirmFooter
        busy={busy}
        confirmTitle={t(
          entity.type === "character"
            ? "knowledge.crud.deleteEntityNoteWithProfile"
            : "knowledge.crud.deleteEntityNote",
        )}
        busyLabel={t("knowledge.crud.deleteBusy")}
        confirmLabel={t("knowledge.crud.deleteConfirm")}
        onCancel={onClose}
        onConfirm={confirm}
        cancelRef={cancelRef}
      />
    </Modal>
  );
}
