/**
 * The character voice profile (contract 2.3) — the dossier's psychological
 * and linguistic cards as real editable fields over the kernel row.
 *
 * Rendered only for character dossiers (D9): a place or organisation has
 * no Want/Need/Lie and no speech habits, so the cards stand absent there,
 * never disabled. No row yet answers 404 and the form stands blank —
 * empty means empty, never example content (G5). One save upserts the
 * whole profile; the server normalises the one-per-line lists and stamps
 * origin="user", and the read re-asks so the form re-renders from the
 * server's row. A refused save keeps every answer and names the loss-free
 * retry, the dossier dialogs' own discipline.
 */
import { useEffect, useState } from "react";

import type { Entity } from "@shell/lib/api/client";
import { statusOf } from "@shell/lib/api/errors";
import { useTranslation, type MessageKey } from "@shell/lib/i18n";
import { CARD_EYEBROW, FOCUS } from "@shell/ui/card";
import { Icon } from "@shell/ui/icons";
import { Input } from "@shell/ui/input";

import { ErrorLine, Spinner } from "./dialogPrimitives";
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

function lines(value: string): string[] {
  return value.split("\n");
}

export function VoiceProfileCard({ entity }: { entity: Entity }) {
  const t = useTranslation();
  const isCharacter = entity.type === "character";
  const profile = useVoiceProfileQuery(isCharacter ? entity.id : null);
  const update = useUpdateVoiceProfile();
  const [fields, setFields] = useState<Fields>(EMPTY);
  const [failed, setFailed] = useState(false);

  // The server's row seeds the form once it lands; a 404 leaves the blank
  // form standing exactly as initialised.
  useEffect(() => {
    const row = profile.data;
    if (row === undefined) return;
    setFields({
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
    });
  }, [profile.data]);

  if (!isCharacter) return null;

  const busy = update.isPending;
  const readFailed = profile.isError && statusOf(profile.error) !== 404;
  const disabled = busy || profile.isPending || readFailed;

  const set = (key: keyof Fields) => (value: string) =>
    setFields((current) => ({ ...current, [key]: value }));

  function save() {
    setFailed(false);
    const changes: VoiceProfileChanges = {
      want: fields.want.trim() === "" ? null : fields.want,
      need: fields.need.trim() === "" ? null : fields.need,
      lie: fields.lie.trim() === "" ? null : fields.lie,
      catchphrases: lines(fields.catchphrases),
      taboo_words: lines(fields.taboo_words),
      example_lines: lines(fields.example_lines),
    };
    for (const key of TEXT_FIELDS) {
      changes[key] = fields[key].trim() === "" ? null : fields[key];
    }
    update.mutate(
      { entityId: entity.id, changes },
      { onError: () => setFailed(true) },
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
      value={fields[key]}
      disabled={disabled}
      {...(hint !== undefined ? { hint } : {})}
      onChange={(event) => set(key)(event.target.value)}
      className="resize-y leading-relaxed"
    />
  );

  return (
    <>
      <div data-testid="dossier-voice-psych" className="flex flex-col gap-2">
        <h3 className={CARD_EYEBROW + " flex items-center gap-1.5"}>
          <Icon name="person" size={13} /> {t("knowledge.dossiers.psychProfile")}
        </h3>
        {field("want", t("knowledge.voiceProfile.want"), 2)}
        {field("need", t("knowledge.voiceProfile.need"), 2)}
        {field("lie", t("knowledge.voiceProfile.lie"), 2)}
      </div>
      <div data-testid="dossier-voice-linguistic" className="flex flex-col gap-2">
        <h3 className={CARD_EYEBROW + " flex items-center gap-1.5"}>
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
          disabled={disabled}
          onClick={save}
          className={
            "inline-flex items-center gap-1.5 rounded-[var(--radius-control)] bg-primary px-3 py-1.5 text-meta font-medium text-primary-foreground transition-[opacity,background-color] hover:opacity-95 " +
            FOCUS +
            (disabled ? " cursor-not-allowed opacity-60" : "")
          }
        >
          {busy && <Spinner />}
          {busy ? t("knowledge.crud.busy") : t("knowledge.crud.save")}
        </button>
      </div>
    </>
  );
}
