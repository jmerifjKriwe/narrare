/**
 * The relation CRUD dialogs, split out of crudDialogs.tsx: create, edit,
 * delete and merge over the dialog primitives.
 */

import { useId, useRef, useState } from "react";

import type { Entity, Relation } from "@shell/lib/api/client";
import { useTranslation } from "@shell/lib/i18n";
import {
  useAddRelation,
  useDeleteRelation,
  useMergeEntities,
  useUpdateRelation,
} from "./knowledgeQuery";
import { useEscapeRefusal } from "@shell/ui/modalKeys";

import { relationTypeLabel, relationTypeOptions, resolveRelationType } from "./relations";
import {
  CONFIRM_PANEL,
  FORM_PANEL,
  RELATION_TYPE_MAX,
  SERIF,
  ConfirmBadge,
  ConfirmFooter,
  EntityOptions,
  ErrorLine,
  FormFooter,
  FormHeader,
  LabelledInput,
  LabelledSelect,
  LabelledTextarea,
  Modal,
} from "./dialogPrimitives";

// --- The relation create ---------------------------------------------------

export function CreateRelationDialog({
  novelId,
  entities,
  from,
  openerId,
  onClose,
}: {
  novelId: string;
  entities: readonly Entity[];
  /** The fixed start when a dossier opens the box; null offers a from select. */
  from: Entity | null;
  openerId: string;
  onClose: () => void;
}) {
  const t = useTranslation();
  const initialFrom = from?.id ?? "";
  const [fromId, setFromId] = useState(initialFrom);
  const [toId, setToId] = useState("");
  const [typeInput, setTypeInput] = useState("");
  const [note, setNote] = useState("");
  const [attempted, setAttempted] = useState(false);
  const [error, setError] = useState(false);
  const [duplicate, setDuplicate] = useState(false);
  const add = useAddRelation();
  const busy = add.isPending;
  const dirty = fromId !== initialFrom || toId !== "" || typeInput !== "" || note !== "";
  // The edit's Escape hold (#1024): while a write runs or answers stand
  // unsaved, the key speaks the reason instead of holding silently.
  const escapeRefusal = useEscapeRefusal(busy, dirty);

  const fromRef = useRef<HTMLSelectElement | null>(null);
  const toRef = useRef<HTMLSelectElement | null>(null);
  const headingId = useId();
  const listId = useId();
  const resolvedType = resolveRelationType(t, typeInput);

  function save() {
    setError(false);
    setDuplicate(false);
    setAttempted(true);
    if (fromId === "" || toId === "" || resolvedType === "") return;
    add.mutate(
      {
        entityId: fromId,
        toEntityId: toId,
        relationType: resolvedType,
        note: note.trim() === "" ? null : note.trim(),
      },
      {
        onSuccess: onClose,
        onError: (err) => {
          setError(true);
          setDuplicate((err as { status?: number }).status === 409);
        },
      },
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
      focusRef={from === null ? fromRef : toRef}
      panelClassName={FORM_PANEL}
    >
      <FormHeader headingId={headingId} title={t("knowledge.crud.addRelationTitle")} busy={busy} dirty={dirty} onClose={onClose} />
      {from === null ? (
        <LabelledSelect
          label={t("knowledge.crud.fromLabel")}
          value={fromId}
          onChange={setFromId}
          selectRef={fromRef}
          {...(attempted && fromId === "" ? { error: t("knowledge.crud.fromRequired") } : {})}
        >
          <EntityOptions entities={entities} />
        </LabelledSelect>
      ) : (
        <div>
          <span className="mb-1 block text-meta font-medium text-foreground">{t("knowledge.crud.fromLabel")}</span>
          <p className="rounded-[var(--radius-sm)] border border-rule bg-surface-container-low px-2.5 py-1.5 text-body text-foreground">{from.name}</p>
        </div>
      )}
      <LabelledSelect
        label={t("knowledge.crud.toLabel")}
        value={toId}
        onChange={setToId}
        selectRef={toRef}
        {...(attempted && toId === "" ? { error: t("knowledge.crud.toRequired") } : {})}
      >
        <EntityOptions entities={entities} />
      </LabelledSelect>
      <LabelledInput
        label={t("knowledge.crud.relationTypeLabel")}
        value={typeInput}
        onChange={setTypeInput}
        maxLength={RELATION_TYPE_MAX}
        list={listId}
        hint={t("knowledge.crud.relationTypeHint")}
        {...(attempted && resolvedType === "" ? { error: t("knowledge.crud.relationTypeRequired") } : {})}
      />
      <datalist id={listId}>
        {relationTypeOptions(t).map((option) => (
          <option key={option.key} value={option.label} />
        ))}
      </datalist>
      <LabelledTextarea label={t("knowledge.crud.noteLabel")} value={note} onChange={setNote} />
      {error && (
        <ErrorLine message={duplicate ? t("knowledge.crud.relationExists") : t("knowledge.crud.error")} onRetry={save} />
      )}
      <FormFooter busy={busy} onClose={onClose} onSave={save} />
    </Modal>
  );
}

// --- The relation edit -----------------------------------------------------

export function EditRelationDialog({
  relation,
  entities,
  openerId,
  onClose,
}: {
  relation: Relation;
  entities: readonly Entity[];
  openerId: string;
  onClose: () => void;
}) {
  const t = useTranslation();
  const nameById = new Map(entities.map((row) => [row.id, row.name]));
  const fromName = nameById.get(relation.from_entity_id) ?? relation.from_entity_id;
  const toName = nameById.get(relation.to_entity_id) ?? relation.to_entity_id;
  const initialType = relationTypeLabel(t, relation.relation_type);
  const initialNote = relation.note ?? "";
  const [typeInput, setTypeInput] = useState(initialType);
  const [note, setNote] = useState(initialNote);
  const [attempted, setAttempted] = useState(false);
  const [error, setError] = useState(false);
  const [duplicate, setDuplicate] = useState(false);
  const update = useUpdateRelation();
  const busy = update.isPending;
  const dirty = typeInput !== initialType || note !== initialNote;
  // The edit's Escape hold (#1024): while a write runs or answers stand
  // unsaved, the key speaks the reason instead of holding silently.
  const escapeRefusal = useEscapeRefusal(busy, dirty);

  const typeRef = useRef<HTMLInputElement | null>(null);
  const headingId = useId();
  const listId = useId();
  const resolvedType = resolveRelationType(t, typeInput, relation.relation_type);

  function save() {
    setError(false);
    setDuplicate(false);
    setAttempted(true);
    if (resolvedType === "") return;
    update.mutate(
      {
        relationId: relation.id,
        relationType: resolvedType,
        note: note.trim() === "" ? null : note.trim(),
      },
      {
        onSuccess: onClose,
        onError: (err) => {
          setError(true);
          setDuplicate((err as { status?: number }).status === 409);
        },
      },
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
      focusRef={typeRef}
      panelClassName={FORM_PANEL}
    >
      <FormHeader headingId={headingId} title={t("knowledge.crud.editRelationTitle")} busy={busy} dirty={dirty} onClose={onClose} />
      <p className="text-meta font-semibold text-foreground">
        {fromName} → {toName}
      </p>
      <LabelledInput
        label={t("knowledge.crud.relationTypeLabel")}
        value={typeInput}
        onChange={setTypeInput}
        inputRef={typeRef}
        maxLength={RELATION_TYPE_MAX}
        list={listId}
        hint={t("knowledge.crud.editRelationHint")}
        {...(attempted && resolvedType === "" ? { error: t("knowledge.crud.relationTypeRequired") } : {})}
      />
      <datalist id={listId}>
        {relationTypeOptions(t).map((option) => (
          <option key={option.key} value={option.label} />
        ))}
      </datalist>
      <LabelledTextarea label={t("knowledge.crud.noteLabel")} value={note} onChange={setNote} />
      {error && (
        <ErrorLine message={duplicate ? t("knowledge.crud.relationExists") : t("knowledge.crud.error")} onRetry={save} />
      )}
      <FormFooter busy={busy} onClose={onClose} onSave={save} />
    </Modal>
  );
}

// --- The relation delete ---------------------------------------------------

export function DeleteRelationDialog({
  relation,
  entities,
  openerId,
  onClose,
  fallbackFocusId = "dossier-relations",
}: {
  relation: Relation;
  entities: readonly Entity[];
  openerId: string;
  onClose: () => void;
  /** The relations list that survives the edge's removal, for focus. */
  fallbackFocusId?: string;
}) {
  const t = useTranslation();
  const nameById = new Map(entities.map((row) => [row.id, row.name]));
  const fromName = nameById.get(relation.from_entity_id) ?? relation.from_entity_id;
  const toName = nameById.get(relation.to_entity_id) ?? relation.to_entity_id;
  const [error, setError] = useState(false);
  const remove = useDeleteRelation();
  const busy = remove.isPending;
  // A running write outranks Escape with its own sentence (#1024).
  const escapeRefusal = useEscapeRefusal(busy, false);

  const cancelRef = useRef<HTMLButtonElement | null>(null);
  const retiredRef = useRef(false);
  const headingId = useId();
  const bodyId = useId();

  function confirm() {
    setError(false);
    remove.mutate(
      { relationId: relation.id },
      {
        onSuccess: () => {
          retiredRef.current = true;
          onClose();
        },
        onError: () => setError(true),
      },
    );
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
          {t("knowledge.crud.deleteRelationTitle")}
        </h2>
        <p id={bodyId} className="mt-0.5 text-meta leading-snug text-muted">
          {t("knowledge.crud.deleteRelationBody", {
            from: fromName,
            to: toName,
            type: relationTypeLabel(t, relation.relation_type),
          })}
        </p>
      </div>
      {error && <ErrorLine message={t("knowledge.crud.deleteError")} onRetry={confirm} />}
      <ConfirmFooter
        busy={busy}
        confirmTitle={t("knowledge.crud.deleteRelationNote")}
        busyLabel={t("knowledge.crud.deleteBusy")}
        confirmLabel={t("knowledge.crud.deleteConfirm")}
        onCancel={onClose}
        onConfirm={confirm}
        cancelRef={cancelRef}
      />
    </Modal>
  );
}

// --- The merge -------------------------------------------------------------

export function MergeDialog({
  novelId,
  entities,
  source,
  openerId,
  onClose,
  onMerged,
}: {
  novelId: string;
  entities: readonly Entity[];
  /** The fixed source when a dossier opens the box; null offers a source select. */
  source: Entity | null;
  openerId: string;
  onClose: () => void;
  /** The write landed: the home moves the selection to the survivor. */
  onMerged?: (targetId: string) => void;
}) {
  const t = useTranslation();
  const [sourceId, setSourceId] = useState(source?.id ?? "");
  const [targetId, setTargetId] = useState("");
  const [error, setError] = useState(false);
  const merge = useMergeEntities(novelId);
  const busy = merge.isPending;
  // A running write outranks Escape with its own sentence (#1024).
  const escapeRefusal = useEscapeRefusal(busy, false);

  const cancelRef = useRef<HTMLButtonElement | null>(null);
  const headingId = useId();
  const bodyId = useId();

  const sourceName = entities.find((row) => row.id === sourceId)?.name ?? "";
  const targetName = entities.find((row) => row.id === targetId)?.name ?? "";
  const ready = sourceId !== "" && targetId !== "" && sourceId !== targetId;
  const sourceEntity = entities.find((row) => row.id === sourceId);
  const targetEntity = entities.find((row) => row.id === targetId);
  const voiceNotCarried =
    sourceEntity?.type === "character" && targetEntity !== undefined && targetEntity.type !== "character";

  function confirm() {
    setError(false);
    if (!ready) return;
    merge.mutate(
      { sourceId, targetId },
      {
        onSuccess: (target) => {
          onMerged?.(target.id);
          onClose();
        },
        onError: () => setError(true),
      },
    );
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
    >
      <ConfirmBadge icon="copy" />
      <div>
        <h2 id={headingId} className={`${SERIF} text-body font-semibold text-foreground`}>
          {t("knowledge.crud.mergeTitle")}
        </h2>
        <p id={bodyId} className="mt-0.5 text-meta leading-snug text-muted">
          {ready
            ? t("knowledge.crud.mergeBody", { source: sourceName, target: targetName })
            : sourceId === ""
              ? t("knowledge.crud.mergeSourceRequired")
              : t("knowledge.crud.mergeTargetRequired")}
        </p>
      </div>
      {source === null ? (
        <LabelledSelect label={t("knowledge.crud.mergeSourceLabel")} value={sourceId} onChange={setSourceId}>
          <EntityOptions entities={entities} />
        </LabelledSelect>
      ) : (
        <div className="text-left">
          <span className="mb-1 block text-meta font-medium text-foreground">{t("knowledge.crud.mergeSourceLabel")}</span>
          <p className="rounded-[var(--radius-sm)] border border-rule bg-surface-container-low px-2.5 py-1.5 text-body text-foreground">{source.name}</p>
        </div>
      )}
      <LabelledSelect label={t("knowledge.crud.mergeTargetLabel")} value={targetId} onChange={setTargetId}>
        <EntityOptions entities={entities} exclude={sourceId} />
      </LabelledSelect>
      <p className="text-eyebrow leading-snug text-danger">{t("knowledge.crud.mergeNote")}</p>
      {voiceNotCarried && (
        <p className="text-meta leading-snug text-danger">{t("knowledge.crud.mergeVoiceNote")}</p>
      )}
      {error && <ErrorLine message={t("knowledge.crud.mergeError")} onRetry={confirm} />}
      <ConfirmFooter
        busy={busy}
        confirmDisabled={!ready}
        confirmTitle={t("knowledge.crud.mergeNote")}
        busyLabel={t("knowledge.crud.mergeBusy")}
        confirmLabel={t("knowledge.crud.mergeConfirm")}
        onCancel={onClose}
        onConfirm={confirm}
        cancelRef={cancelRef}
      />
    </Modal>
  );
}
