/**
 * The Stimmprofil section (contract 2.3, Task 3) — the settings surface's
 * third dirty form, in the owner-approved `settings-allgemein-2` draft's
 * position between the author profile and the Atelier-Standard sections,
 * on the shell's tokens. It edits the author's voice: the shared linguistic
 * core plus the narrative extension (spec 5.1-5.3), at the scope the picker
 * addresses — the user-wide Atelier-Standard default, or one book's own
 * override row (spec A1/A2).
 *
 * The contract is the profile and atelier forms': ONE dirty form with its
 * own state beside theirs, and the save carries only the fields the writer
 * changed — an absent field keeps, a carried null clears, the one-per-line
 * lists ride as normalised arrays. A value reverted to the stored one is no
 * change; a pristine save makes no ask at all. Refusals keep every answer:
 * a 400/422 names itself as the atelier's refusal, anything else wears the
 * family's loss-free line, and the retry re-runs the very ask.
 *
 * Scope is seeded from the server's resolution: picking a book whose
 * override does not stand yet opens on the resolved default row's answers,
 * and only a dirtied save writes the override at that book's scope. No row
 * at either tier (the read's 404) opens the honest blank form — empty means
 * empty, never example content (spec G5/A7). A book the novels read no
 * longer carries reads as unavailable — badge, standing option and
 * resting inputs — never as the default. While the form is dirty the
 * scope picker rests disabled: switching scope would seed another scope's
 * answers over the unsaved ones, so the writer discards first, explicitly.
 * The book-settings face is untouched (spec A2) — this section is the only
 * door, and saving a voice profile never writes a byline (spec A5).
 *
 * Draft deviation, deliberate: the footer's drafted „Browser-Speicher" line
 * reads „lokales Atelier" (the profile form's own correction) — the row
 * lives on the instance, not in a browser store.
 */
import { useState } from "react";

import type { AuthorVoiceProfile } from "@shell/lib/api/client";
import { statusOf } from "@shell/lib/api/errors";
import { useTranslation, type MessageKey } from "@shell/lib/i18n";
import { useNovelsQuery } from "@shell/lib/query";
import { useVoiceDraft, type VoiceDraftSource } from "@shell/lib/voiceDraft";
import { FOCUS, SERIF } from "@shell/ui/card";
import { Icon } from "@shell/ui/icons";
import { Input } from "@shell/ui/input";
import { Select } from "@shell/ui/select";

import {
  useAuthorVoiceProfileQuery,
  useUpdateAuthorVoiceProfile,
  type AuthorVoiceProfileChanges,
} from "./settingsQuery";

const TEXT_FIELDS = [
  "diction",
  "syntax_habits",
  "rhythm_cadence",
  "speech_habits",
  "address_forms",
] as const;

const LIST_FIELDS = ["catchphrases", "taboo_words", "example_lines"] as const;

const NARRATIVE_FIELDS = [
  "narrative_person",
  "tense",
  "pov_habits",
  "narrator_distance",
] as const;

type Fields = Record<(typeof TEXT_FIELDS)[number] | (typeof LIST_FIELDS)[number] | (typeof NARRATIVE_FIELDS)[number], string>;

/** Every text key the draft compares trimmed (core + narrative). */
const ALL_TEXT_FIELDS = [...TEXT_FIELDS, ...NARRATIVE_FIELDS] as const;

const EMPTY: Fields = {
  diction: "",
  syntax_habits: "",
  rhythm_cadence: "",
  speech_habits: "",
  address_forms: "",
  catchphrases: "",
  taboo_words: "",
  example_lines: "",
  narrative_person: "",
  tense: "",
  pov_habits: "",
  narrator_distance: "",
};

const TEXT_LABELS: Record<(typeof TEXT_FIELDS)[number], MessageKey> = {
  diction: "settings.voice.core.diction",
  syntax_habits: "settings.voice.core.syntaxHabits",
  rhythm_cadence: "settings.voice.core.rhythmCadence",
  speech_habits: "settings.voice.core.speechHabits",
  address_forms: "settings.voice.core.addressForms",
};

const LIST_LABELS: Record<(typeof LIST_FIELDS)[number], MessageKey> = {
  catchphrases: "settings.voice.core.catchphrases",
  taboo_words: "settings.voice.core.tabooWords",
  example_lines: "settings.voice.core.exampleLines",
};

const NARRATIVE_LABELS: Record<(typeof NARRATIVE_FIELDS)[number], MessageKey> = {
  narrative_person: "settings.voice.narrative.narrativePerson",
  tense: "settings.voice.narrative.tense",
  pov_habits: "settings.voice.narrative.povHabits",
  narrator_distance: "settings.voice.narrative.narratorDistance",
};

function fieldsFromRow(row: AuthorVoiceProfile): Fields {
  return {
    diction: row.diction ?? "",
    syntax_habits: row.syntax_habits ?? "",
    rhythm_cadence: row.rhythm_cadence ?? "",
    speech_habits: row.speech_habits ?? "",
    address_forms: row.address_forms ?? "",
    catchphrases: row.catchphrases.join("\n"),
    taboo_words: row.taboo_words.join("\n"),
    example_lines: row.example_lines.join("\n"),
    narrative_person: row.narrative_person ?? "",
    tense: row.tense ?? "",
    pov_habits: row.pov_habits ?? "",
    narrator_distance: row.narrator_distance ?? "",
  };
}

export function AuthorVoiceProfileForm() {
  const t = useTranslation();
  const novels = useNovelsQuery();

  // The addressed scope: "" is the user-wide Atelier-Standard default, a
  // novel id is that book's override scope. The picker shows every book by
  // title; the badge names the scope being edited.
  const [scope, setScope] = useState("");
  const novelId = scope === "" ? null : scope;
  const profile = useAuthorVoiceProfileQuery(novelId);
  const update = useUpdateAuthorVoiceProfile();
  const [error, setError] = useState<(Error & { status?: number }) | null>(null);

  const readFailed = profile.isError && statusOf(profile.error) !== 404;
  const loading = profile.isPending;

  // The answers, transient against the stored baseline the server resolved
  // for this scope — the shared voice-draft hook owns the seeding (first
  // read, scope switch, background merge) and the diff-only save body. A
  // 404 seeds the honest blank; a failed read keeps the standing answers.
  const source: VoiceDraftSource<AuthorVoiceProfile> = profile.isPending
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
  const draft = useVoiceDraft<AuthorVoiceProfile, Fields>({
    seedKey: scope,
    source,
    empty: EMPTY,
    textKeys: ALL_TEXT_FIELDS,
    listKeys: LIST_FIELDS,
    toFields: fieldsFromRow,
  });
  const { fields, dirty, changes, seeded } = draft;

  const scopeNovel = (novels.data ?? []).find((novel) => novel.id === scope);
  // An addressed book the novels read no longer carries (deleted or
  // archived elsewhere) is unavailable — and so is an addressed book
  // while the novels read is in error, even when a refresh failure
  // retains the cached list with the book still in it: availability is
  // unproven then, and the backend accepts archived books. Never the
  // default: the badge and the picker's standing option say so, and the
  // inputs rest until the writer picks a scope that stands (below).
  const scopeUnavailable =
    scope !== "" && (novels.isError || (novels.data !== undefined && scopeNovel === undefined));
  const scopeName =
    scope === ""
      ? t("settings.voice.scope.default")
      : scopeUnavailable || scopeNovel === undefined
        ? t("settings.voice.scope.unavailable")
        : scopeNovel.title;

  const busy = update.isPending;
  // The inputs rest until the addressed scope is seeded, on a failed
  // read, or on an unavailable book; the scope picker keeps its own
  // condition so the writer can still walk away from a failed read.
  const disabled = busy || loading || readFailed || scopeUnavailable || !seeded;

  /** The one save: diff against the baseline and ride the mutation with only
   *  the dirtied fields, at the addressed scope. The saved truth stands in
   *  the fields at once, from the server's own row. */
  function save() {
    if (busy || loading || !dirty || scopeUnavailable || !seeded) return;
    setError(null);
    update.mutate(
      { novelId, changes: changes as AuthorVoiceProfileChanges },
      {
        onSuccess: (data) => {
          draft.reseed(fieldsFromRow(data), `${data.id}|${data.updated_at}`);
        },
        onError: (cause) => setError(cause),
      },
    );
  }

  /** Verwerfen: back to the resolved scope's stored answers, every face
   *  retired. */
  function discard() {
    if (!seeded) return;
    draft.resetFields();
    setError(null);
  }

  /** The scope switch: the previous scope's answers retire at once, and the
   *  new scope's resolved row seeds when its read lands. The picker rests
   *  disabled while dirty (below), so no unsaved answer is lost here. */
  function switchScope(value: string) {
    setScope(value);
    draft.beginScope();
    setError(null);
  }
  const set = (key: keyof Fields) => (value: string) => draft.setField(key, value);

  const textAreaField = (key: (typeof TEXT_FIELDS)[number]) => (
    <div key={key} className="space-y-1.5">
      <label
        htmlFor={`settings-author-voice-${key}`}
        className="block text-eyebrow font-semibold uppercase tracking-wider text-foreground"
      >
        {t(TEXT_LABELS[key])}
      </label>
      <Input
        id={`settings-author-voice-${key}`}
        multiline
        rows={3}
        value={fields[key]}
        disabled={disabled}
        onChange={(event) => set(key)(event.target.value)}
        className="resize-y leading-relaxed"
      />
    </div>
  );

  const listField = (key: (typeof LIST_FIELDS)[number]) => (
    <div key={key} className="space-y-1.5">
      <label
        htmlFor={`settings-author-voice-${key}`}
        className="block text-eyebrow font-semibold uppercase tracking-wider text-foreground"
      >
        {t(LIST_LABELS[key])}
      </label>
      <Input
        id={`settings-author-voice-${key}`}
        multiline
        rows={2}
        hint={t("settings.voice.core.onePerLine")}
        value={fields[key]}
        disabled={disabled}
        onChange={(event) => set(key)(event.target.value)}
        className="resize-y leading-relaxed"
      />
    </div>
  );

  const narrativeField = (key: (typeof NARRATIVE_FIELDS)[number]) => (
    <div key={key} className="space-y-1.5">
      <label
        htmlFor={`settings-author-voice-${key}`}
        className="block text-eyebrow font-semibold uppercase tracking-wider text-foreground"
      >
        {t(NARRATIVE_LABELS[key])}
      </label>
      <Input
        id={`settings-author-voice-${key}`}
        type="text"
        value={fields[key]}
        disabled={disabled}
        onChange={(event) => set(key)(event.target.value)}
      />
    </div>
  );

  return (
    <section aria-labelledby="settings-voice-heading" className="space-y-6 pt-2">
      <div className="flex items-baseline justify-between border-b border-border pb-2.5">
        <div>
          <h2 id="settings-voice-heading" className={`${SERIF} text-title font-normal text-foreground`}>
            {t("settings.voice.heading")}
          </h2>
          <p className="mt-0.5 max-w-2xl text-meta text-muted">{t("settings.voice.sub")}</p>
        </div>
        {dirty && (
          <span className="inline-flex items-center gap-1.5 rounded-full bg-primary/10 px-2.5 py-0.5 text-meta font-medium text-primary">
            <span aria-hidden="true" className="h-1.5 w-1.5 animate-pulse rounded-full bg-primary" />
            {t("settings.voice.dirty")}
          </span>
        )}
      </div>

      <form
        aria-label={t("settings.voice.heading")}
        onSubmit={(event) => {
          event.preventDefault();
          save();
        }}
        className="space-y-6 rounded-[var(--radius-control)] border border-border bg-card p-6"
      >
        {/* Geltungsbereich — the scope switch: the Atelier-Standard default
            or one book by title addresses the row being edited. */}
        <div className="space-y-2 border-b border-rule pb-2">
          <div className="flex flex-col justify-between gap-2 sm:flex-row sm:items-center">
            <label
              htmlFor="settings-author-voice-scope"
              className="block text-eyebrow font-semibold uppercase tracking-wider text-foreground"
            >
              {t("settings.voice.scope.label")}
            </label>
            <span className="self-start rounded-[var(--radius-control)] bg-primary/10 px-2 py-0.5 text-xs font-medium text-primary sm:self-auto">
              {scopeName}
            </span>
          </div>
          <Select
            id="settings-author-voice-scope"
            name="voice_scope"
            value={scope}
            disabled={busy || loading || dirty}
            options={[
              { value: "", label: t("settings.voice.scope.default") },
              ...(novels.data ?? []).map((novel) => ({
                value: novel.id,
                // While unavailable (incl. a failed refresh retaining the
                // cached book) the addressed option wears the unavailable
                // label, never the cached title.
                label: novel.id === scope && scopeUnavailable ? scopeName : novel.title,
              })),
              // An unavailable book (deleted/archived elsewhere, or a
              // failed novels read) keeps its option standing under the
              // unavailable label (scopeName) — never the default's;
              // the novels error line below names the retry.
              ...(scope !== "" && !(novels.data ?? []).some((novel) => novel.id === scope)
                ? [{ value: scope, label: scopeName }]
                : []),
            ]}
            onChange={switchScope}
            wrapperClassName="w-full sm:w-64"
          />
{novels.isError && (
            <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-[var(--radius-control)] border border-danger/40 bg-panel px-3 py-2">
              <p className="text-meta text-danger">{t("settings.voice.scope.novelsFailed")}</p>
              <button
                type="button"
                disabled={busy}
                onClick={() => void novels.refetch()}
                className={`rounded-[var(--radius-control)] border border-border bg-surface-container-low px-3 py-1.5 text-meta font-medium text-foreground transition-colors hover:bg-surface-container ${FOCUS} ${busy ? "cursor-not-allowed opacity-50" : ""}`}
              >
                {t("settings.retry")}
              </button>
            </div>
          )}
          {/* While the novels read is in error, its alert+retry above is
              already the notice; the unavailable note would only repeat it. */}
          {scopeUnavailable && !novels.isError && (
            <div role="alert" className="rounded-[var(--radius-control)] border border-danger/40 bg-panel px-3 py-2">
              <p className="text-meta text-danger">{t("settings.voice.scope.unavailableNote")}</p>
            </div>
          )}
          <p className="text-meta leading-relaxed text-muted">{t("settings.voice.scope.helper")}</p>
        </div>

        {/* Sprachlicher Kern — the five free-text fields, then the three
            one-per-line lists. */}
        <div className="space-y-5">
          <h3 className="text-eyebrow font-semibold uppercase tracking-wider text-muted">
            {t("settings.voice.core.heading")}
          </h3>
          <div className="space-y-4">{TEXT_FIELDS.map(textAreaField)}</div>
          <div className="grid grid-cols-1 gap-4 pt-2 md:grid-cols-3">{LIST_FIELDS.map(listField)}</div>
        </div>

        {/* Erzählerische Haltung — the author-only narrative extension. */}
        <div className="space-y-5 border-t border-rule pt-2">
          <h3 className="pt-2 text-eyebrow font-semibold uppercase tracking-wider text-muted">
            {t("settings.voice.narrative.heading")}
          </h3>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {NARRATIVE_FIELDS.map(narrativeField)}
          </div>
        </div>

        {/* The read's failure: the last standing answers stay, the retry
            re-asks the scope. */}
        {readFailed && (
          <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-[var(--radius-control)] border border-danger/40 bg-panel px-3 py-2">
            <p className="text-meta text-danger">{t("settings.voice.loadFailed")}</p>
            <button
              type="button"
              disabled={busy}
              onClick={() => void profile.refetch()}
              className={`rounded-[var(--radius-control)] border border-border bg-surface-container-low px-3 py-1.5 text-meta font-medium text-foreground transition-colors hover:bg-surface-container ${FOCUS} ${busy ? "cursor-not-allowed opacity-50" : ""}`}
            >
              {t("settings.retry")}
            </button>
          </div>
        )}

        {/* The refusal faces: answers stay, the retry re-runs the ask. */}
        {error !== null && (
          <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-[var(--radius-control)] border border-danger/40 bg-panel px-3 py-2">
            <p className="text-meta text-danger">
              {error.status === 400 || error.status === 422 ? t("settings.voice.refused") : t("settings.voice.error")}
            </p>
            <button
              type="button"
              disabled={busy}
              onClick={save}
              className={`rounded-[var(--radius-control)] border border-border bg-surface-container-low px-3 py-1.5 text-meta font-medium text-foreground transition-colors hover:bg-surface-container ${FOCUS} ${busy ? "cursor-not-allowed opacity-50" : ""}`}
            >
              {t("settings.retry")}
            </button>
          </div>
        )}

        {/* The footer: the honest local note, then Verwerfen / Speichern. */}
        <div className="flex flex-col justify-between gap-4 border-t border-rule pt-4 sm:flex-row sm:items-center">
          <div className="flex items-center gap-2 text-meta text-muted">
            <span className="shrink-0 text-primary">
              <Icon name="clock" size={16} />
            </span>
            <span>{t("settings.voice.saveNote")}</span>
          </div>
          <div className="flex items-center gap-3 self-end sm:self-auto">
            <button
              type="button"
              disabled={busy || loading || !seeded}
              onClick={discard}
              className={`rounded-[var(--radius-control)] px-4 py-2 text-meta font-medium text-muted transition-colors hover:bg-surface-container hover:text-foreground ${FOCUS} ${busy || loading || !seeded ? "cursor-not-allowed opacity-50" : ""}`}
            >
              {t("settings.voice.discard")}
            </button>
            <button
              type="submit"
              disabled={busy || loading || !dirty || readFailed || scopeUnavailable || !seeded}
              className={`rounded-[var(--radius-control)] bg-primary px-4 py-2 text-meta font-semibold text-primary-foreground transition-[opacity,background-color] hover:opacity-95 ${FOCUS} ${busy || loading || !dirty || scopeUnavailable || !seeded ? "cursor-not-allowed opacity-60" : ""}`}
            >
              {busy ? t("settings.saving") : t("settings.voice.save")}
            </button>
          </div>
        </div>
      </form>
    </section>
  );
}
