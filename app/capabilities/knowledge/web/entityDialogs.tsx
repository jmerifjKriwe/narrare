/**
 * The entity CRUD dialogs, split out of crudDialogs.tsx: edit and delete
 * over the dialog primitives.
 */

import { useRef, useState } from "react";
import type { Entity } from "@shell/lib/api/client";
import { useTranslation } from "@shell/lib/i18n";
import { useDeleteEntity, useUpdateEntity } from "./knowledgeQuery";
import { useEscapeRefusal } from "@shell/ui/modalKeys";
import { TYPE_KEYS, entityTypeLabel } from "./entityTypes";
import {
  NAME_MAX,
  KnowledgeDeleteConfirm,
  KnowledgeFormDialog,
  ErrorLine,
  FormFooter,
  LabelledInput,
  LabelledSelect,
  LabelledTextarea,
  VoiceLossNote,
  formCrossClassName,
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
    <KnowledgeFormDialog
      title={t("knowledge.crud.editEntityTitle")}
      held={busy || dirty}
      crossClassName={formCrossClassName(busy || dirty)}
      openerId={openerId}
      onClose={onClose}
      refusal={escapeRefusal}
      initialFocusRef={nameRef}
    >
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
        <VoiceLossNote messageKey="knowledge.crud.editRetypeVoiceNote" />
      )}
      <LabelledTextarea label={t("knowledge.crud.descriptionLabel")} value={content} onChange={setContent} />
      {error && <ErrorLine message={t("knowledge.crud.error")} onRetry={save} />}
      <FormFooter busy={busy} onClose={onClose} onSave={save} />
    </KnowledgeFormDialog>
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
    <KnowledgeDeleteConfirm
      title={t("knowledge.crud.deleteEntityTitle")}
      body={t(
        entity.type === "character"
          ? "knowledge.crud.deleteEntityBodyWithProfile"
          : "knowledge.crud.deleteEntityBody",
        { name: entity.name, count: relationCount },
      )}
      confirmTitle={t(
        entity.type === "character"
          ? "knowledge.crud.deleteEntityNoteWithProfile"
          : "knowledge.crud.deleteEntityNote",
      )}
      openerId={openerId}
      busy={busy}
      error={error}
      onClose={onClose}
      refusal={escapeRefusal}
      cancelRef={cancelRef}
      survivorFocusId={fallbackFocusId}
      retiredRef={retiredRef}
      onConfirm={confirm}
    />
  );
}
