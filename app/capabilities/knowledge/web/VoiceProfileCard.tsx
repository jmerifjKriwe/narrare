/**
 * The character voice profile (contract 2.3) — the dossier's psychological
 * and linguistic cards as real editable fields over the kernel row.
 *
 * Rendered only for character dossiers (D9): a place or organisation has
 * no Want/Need/Lie and no speech habits, so the cards stand absent there,
 * never disabled. No row yet answers 404 and the form stands blank —
 * empty means empty, never example content (G5). One save upserts the
 * profile diff-only: only the fields changed against the stored
 * baseline ride (an absent field keeps the server's value, a blanked
 * field carries its clear), the server normalises the one-per-line
 * lists and stamps origin="user", and the saved row re-seeds the form.
 * A refused save keeps every answer and names the loss-free retry, the
 * dossier dialogs' own discipline. A background refetch merges against
 * a dirty draft instead of eating it (the shared voice-draft hook).
 */
import { useState } from "react";

import type { Entity, VoiceProfile } from "@shell/lib/api/client";
import { useVoiceDraft, type VoiceDraftSource } from "@shell/lib/voiceDraft";
import { statusOf } from "@shell/lib/api/errors";
import { useTranslation, type MessageKey } from "@shell/lib/i18n";
import { CARD_EYEBROW, FOCUS } from "@shell/ui/card";
import { Icon } from "@shell/ui/icons";
import { Input } from "@shell/ui/input";

import { Spinner } from "@shell/ui/spinner";

import { ErrorLine } from "./dialogPrimitives";
import {
  useUpdateVoiceProfile,
  useVoiceProfileQuery,
  type VoiceProfileChanges,
} from "./knowledgeQuery";

type Fields = {
  want: string;
  need: string;
  lie: string;
  diction: string;
  syntax_habits: string;
  rhythm_cadence: string;
  speech_habits: string;
  address_forms: string;
  catchphrases: string;
  taboo_words: string;
  example_lines: string;
};

const EMPTY: Fields = {
  want: "",
  need: "",
  lie: "",
  diction: "",
  syntax_habits: "",
  rhythm_cadence: "",
  speech_habits: "",
  address_forms: "",
  catchphrases: "",
  taboo_words: "",
  example_lines: "",
};

const TEXT_FIELDS = [
  "diction",
  "syntax_habits",
  "rhythm_cadence",
  "speech_habits",
  "address_forms",
] as const;

const LIST_FIELDS = ["catchphrases", "taboo_words", "example_lines"] as const;

/** Every text key the draft compares trimmed (psychological + core). */
const ALL_TEXT_FIELDS = ["want", "need", "lie", ...TEXT_FIELDS] as const;

const TEXT_LABELS: Record<(typeof TEXT_FIELDS)[number], MessageKey> = {
  diction: "knowledge.voiceProfile.diction",
  syntax_habits: "knowledge.voiceProfile.syntaxHabits",
  rhythm_cadence: "knowledge.voiceProfile.rhythmCadence",
  speech_habits: "knowledge.voiceProfile.speechHabits",
  address_forms: "knowledge.voiceProfile.addressForms",
};

const LIST_LABELS: Record<(typeof LIST_FIELDS)[number], MessageKey> = {
  catchphrases: "knowledge.voiceProfile.catchphrases",
  taboo_words: "knowledge.voiceProfile.tabooWords",
  example_lines: "knowledge.voiceProfile.exampleLines",
};

function fieldsFromRow(row: VoiceProfile): Fields {
  return {
    want: row.want ?? "",
    need: row.need ?? "",
    lie: row.lie ?? "",
    diction: row.diction ?? "",
    syntax_habits: row.syntax_habits ?? "",
    rhythm_cadence: row.rhythm_cadence ?? "",
    speech_habits: row.speech_habits ?? "",
    address_forms: row.address_forms ?? "",
    catchphrases: row.catchphrases.join("\n"),
    taboo_words: row.taboo_words.join("\n"),
    example_lines: row.example_lines.join("\n"),
  };
}

export function VoiceProfileCard({ entity }: { entity: Entity }) {
  const t = useTranslation();
  const isCharacter = entity.type === "character";
  const profile = useVoiceProfileQuery(isCharacter ? entity.id : null);
  const update = useUpdateVoiceProfile();
  const [failed, setFailed] = useState(false);

  // The answers, transient against the stored baseline — the shared
  // voice-draft hook owns the seeding (first read, entity switch,
  // background merge) and the diff-only save body. A 404 leaves the
  // blank form standing (empty means empty, G5); a failed read keeps
  // the standing answers.
  const source: VoiceDraftSource<VoiceProfile> = profile.isPending
    ? { status: "pending" }
    : profile.isError
      ? statusOf(profile.error) === 404
        ? { status: "missing" }
        : { status: "failed" }
      : profile.data !== undefined
        ? {
            status: "ok",
            row: profile.data,
            version: `${profile.data.id}|${profile.data.updated_at}`,
          }
        : { status: "pending" };
  const draft = useVoiceDraft<VoiceProfile, Fields>({
    seedKey: entity.id,
    source,
    empty: EMPTY,
    textKeys: ALL_TEXT_FIELDS,
    listKeys: LIST_FIELDS,
    toFields: fieldsFromRow,
  });

  if (!isCharacter) return null;

  const busy = update.isPending;
  const readFailed = profile.isError && statusOf(profile.error) !== 404;
  const disabled = busy || profile.isPending || readFailed || !draft.seeded;
  // A pristine save asks nothing (the author form's rule): the button
  // rests until an answer differs from the stored baseline.
  const saveDisabled = disabled || !draft.dirty;

  const set = (key: keyof Fields) => (value: string) => draft.setField(key, value);

  function save() {
    if (disabled || saveDisabled) return;
    setFailed(false);
    update.mutate(
      {
        entityId: entity.id,
        changes: draft.changes as VoiceProfileChanges,
      },
      {
        onSuccess: (data) => {
          draft.reseed(fieldsFromRow(data), `${data.id}|${data.updated_at}`);
        },
        onError: () => setFailed(true),
      },
    );
  }

  const field = (
    key: keyof Fields,
    label: string,
    rows: number,
    hint?: string,
  ) => (
    <Input
      key={key}
      multiline
      rows={rows}
      label={label}
      value={draft.fields[key]}
      disabled={disabled}
      {...(hint !== undefined ? { hint } : {})}
      onChange={(event) => set(key)(event.target.value)}
      className="resize-y leading-relaxed"
    />
  );

  return (
    <>
      <div data-testid="dossier-voice-psych" className="flex flex-col gap-2">
        <h3 className={`${CARD_EYEBROW} flex items-center gap-1.5`}>
          <Icon name="person" size={13} /> {t("knowledge.dossiers.psychProfile")}
        </h3>
        {field("want", t("knowledge.voiceProfile.want"), 2)}
        {field("need", t("knowledge.voiceProfile.need"), 2)}
        {field("lie", t("knowledge.voiceProfile.lie"), 2)}
      </div>
      <div data-testid="dossier-voice-linguistic" className="flex flex-col gap-2">
        <h3 className={`${CARD_EYEBROW} flex items-center gap-1.5`}>
          <Icon name="chat" size={13} /> {t("knowledge.dossiers.linguisticProfile")}
        </h3>
        {TEXT_FIELDS.map((key) =>
          field(key, t(TEXT_LABELS[key]), 2),
        )}
        {LIST_FIELDS.map((key) =>
          field(key, t(LIST_LABELS[key]), 3, t("knowledge.voiceProfile.onePerLine")),
        )}
      </div>
      {readFailed && (
        <ErrorLine
          message={t("knowledge.crud.error")}
          onRetry={() => {
            void profile.refetch();
          }}
        />
      )}
      {failed && <ErrorLine message={t("knowledge.crud.error")} onRetry={save} />}
      <div className="flex justify-end">
        <button
          type="button"
          data-testid="dossier-voice-profile-save"
          disabled={saveDisabled}
          onClick={save}
          className={
            "inline-flex items-center gap-1.5 rounded-[var(--radius-control)] bg-primary px-3 py-1.5 text-meta font-medium text-primary-foreground transition-[opacity,background-color] hover:opacity-95 " +
            FOCUS +
            (saveDisabled ? " cursor-not-allowed opacity-60" : "")
          }
        >
          {busy && <Spinner />}
          {busy ? t("knowledge.crud.busy") : t("knowledge.crud.save")}
        </button>
      </div>
    </>
  );
}
