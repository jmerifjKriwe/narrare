/**
 * The Atelier-Standard section (#905) — the settings surface's second dirty
 * form, in the Stitch draft's position between the author profile and the
 * offline card. The four wizard answers every new book inherits are user
 * scope, so this surface owns them: the author typology's three cards, the
 * dramatic form's select, the AI role's four cards, and the canon
 * strictness's one-to-five track with its named stops.
 *
 * The contract is the profile form's: ONE dirty form with its own state,
 * and the save carries only the fields the writer changed — an absent field
 * keeps, a carried null clears. The locale rides along always carried (the
 * schema's own rule), read from the row's cache at click time so a language
 * choice that landed moments earlier is never reverted by the rendered
 * answer (#933). A value reverted to the stored one is no change; a
 * pristine save makes no ask at all. Refusals keep every answer: a 422
 * names itself as the atelier's refusal, anything else wears the family's
 * loss-free line, and the retry re-runs the very ask.
 *
 * All four answers are nullable, and an unset answer shows the honest
 * neutral: no typology or role card is marked, the form select opens on
 * „— Keine Form —", and the canon badge says no level is chosen. The range
 * input rests at its middle while the badge names the unset; a pointerdown
 * there (or the first arrow key) commits that resting level, so the obvious
 * first answer takes one gesture rather than a seek. Every field can be
 * returned to the unset state through its clear button (or the select's
 * empty option), and focus moves back to the group's first control so the
 * keyboard writer is never dropped on the body; the stored answer is never
 * guessed.
 *
 * The labels are settings-local: the values are the kernel vocabularies'
 * own ids, but a capability never imports another (rule 1), so the words
 * here are this catalog's, not writing's.
 */
import { useEffect, useRef, useState } from "react";

import { useTranslation, type MessageKey } from "@shell/lib/i18n";
import { queryClient, useUpdateSettings } from "@shell/lib/query";
import { FOCUS } from "@shell/ui/card";
import { Icon } from "@shell/ui/icons";

/** The brand serif, the BookCover pattern: one stack, read from the token. */
const SERIF = "[font-family:var(--font-serif)]";

/** The draft's input face — the card ground, the amber focus border. */
const INPUT = `w-full rounded border border-border bg-panel px-3.5 py-2.5 text-body text-foreground transition-colors focus:border-primary ${FOCUS}`;

/** The three author typologies — the kernel's ids, the draft's cards. */
const TYPOLOGIES: readonly { id: string; label: MessageKey; body: MessageKey }[] = [
  {
    id: "plotter",
    label: "settings.atelier.typology.plotter.label",
    body: "settings.atelier.typology.plotter.body",
  },
  {
    id: "pantser",
    label: "settings.atelier.typology.pantser.label",
    body: "settings.atelier.typology.pantser.body",
  },
  {
    id: "plantser",
    label: "settings.atelier.typology.plantser.label",
    body: "settings.atelier.typology.plantser.body",
  },
];

/** The four AI roles — the kernel's ids, the draft's cards. */
const ROLES: readonly { id: string; label: MessageKey; meta: MessageKey }[] = [
  {
    id: "archivar",
    label: "settings.atelier.role.archivar.label",
    meta: "settings.atelier.role.archivar.meta",
  },
  {
    id: "coautor",
    label: "settings.atelier.role.coautor.label",
    meta: "settings.atelier.role.coautor.meta",
  },
  {
    id: "lektor",
    label: "settings.atelier.role.lektor.label",
    meta: "settings.atelier.role.lektor.meta",
  },
  {
    id: "sparring",
    label: "settings.atelier.role.sparring.label",
    meta: "settings.atelier.role.sparring.meta",
  },
];

/** The five dramatic forms — the wizard's vocabulary, re-keyed here (rule
 *  1: no cross-capability import; the same ids the backend binds). */
const FORMS: readonly { id: string; label: MessageKey }[] = [
  { id: "three-act", label: "settings.atelier.form.threeAct" },
  { id: "heros-journey", label: "settings.atelier.form.herosJourney" },
  { id: "seven-point", label: "settings.atelier.form.sevenPoint" },
  { id: "five-act", label: "settings.atelier.form.fiveAct" },
  { id: "save-the-cat", label: "settings.atelier.form.saveTheCat" },
];

/** The canon's three named stops; the between stops (2/4) carry the number
 *  alone, never an invented name. */
const CANON_NAMES: Record<number, MessageKey> = {
  1: "settings.atelier.canon.free",
  3: "settings.atelier.canon.balanced",
  5: "settings.atelier.canon.strict",
};

/** Where a native range rests while the answer is unset. A pointerdown or
 *  the first arrow key commits it, so level 3 is the one-gesture answer. */
const CANON_REST = 3;

/** The clear targets that need focus moved back after their button unmounts. */
type FocusTarget = "typology" | "role" | "canon";

/** The row's four answers, as the strict read carried them. */
export type AtelierRow = {
  locale: string | null;
  author_typology: string | null;
  dramatic_form: string | null;
  ai_role: string | null;
  canon_strictness: number | null;
};

export function AtelierDefaultsForm({ row }: { row: AtelierRow }) {
  const t = useTranslation();
  const updateSettings = useUpdateSettings();

  // The answers, transient against the stored baseline. The badge shows on
  // any change away from it; the save diffs by VALUE, so a card clicked and
  // clicked back is no write.
  const [typology, setTypology] = useState<string | null>(row.author_typology);
  const [form, setForm] = useState<string | null>(row.dramatic_form);
  const [role, setRole] = useState<string | null>(row.ai_role);
  const [canon, setCanon] = useState<number | null>(row.canon_strictness);
  const [error, setError] = useState<(Error & { status?: number }) | null>(null);

  // Clearing a field unmounts its button; the effect lands focus on the
  // group's first control after that render, so the keyboard writer is not
  // dropped on the body.
  const typologyFirstRef = useRef<HTMLInputElement>(null);
  const roleFirstRef = useRef<HTMLInputElement>(null);
  const canonRef = useRef<HTMLInputElement>(null);
  const [focusAfterClear, setFocusAfterClear] = useState<FocusTarget | null>(null);

  useEffect(() => {
    if (focusAfterClear === null) return;
    if (focusAfterClear === "typology") typologyFirstRef.current?.focus();
    else if (focusAfterClear === "role") roleFirstRef.current?.focus();
    else canonRef.current?.focus();
    setFocusAfterClear(null);
  }, [focusAfterClear]);

  const dirty =
    typology !== row.author_typology ||
    form !== row.dramatic_form ||
    role !== row.ai_role ||
    canon !== row.canon_strictness;
  const busy = updateSettings.isPending;

  /** The one save: diff against the row and ride the mutation with only the
   *  dirtied fields. The locale always rides (the schema's rule), read from
   *  the row's cache at click time (#933), exactly like the profile form. A
   *  carried null is a real change — it clears the stored answer. */
  function save() {
    // A second submit while the first write runs is the same ask, not a new
    // one: the mutation is not re-entered.
    if (busy) return;
    const changes: {
      authorTypology?: string | null;
      dramaticForm?: string | null;
      aiRole?: string | null;
      canonStrictness?: number | null;
    } = {};
    if (typology !== row.author_typology) changes.authorTypology = typology;
    if (form !== row.dramatic_form) changes.dramaticForm = form;
    if (role !== row.ai_role) changes.aiRole = role;
    if (canon !== row.canon_strictness) changes.canonStrictness = canon;
    // Nothing carried is no write — the pristine save rests honestly.
    if (Object.keys(changes).length === 0) return;
    setError(null);
    const next = { typology, form, role, canon };
    const fresh = queryClient.getQueryData<AtelierRow>(["settings", "read"]);
    updateSettings.mutate(
      { locale: fresh === undefined ? row.locale : fresh.locale, ...changes },
      {
        // The saved truth stands in the fields at once; the invalidated row
        // answers with exactly the same values.
        onSuccess: () => {
          setTypology(next.typology);
          setForm(next.form);
          setRole(next.role);
          setCanon(next.canon);
        },
        onError: (cause) => setError(cause),
      },
    );
  }

  /** Verwerfen: back to the row's answers, every face retired. */
  function discard() {
    setTypology(row.author_typology);
    setForm(row.dramatic_form);
    setRole(row.ai_role);
    setCanon(row.canon_strictness);
    setError(null);
  }

  /** The clear affordance: a stored card answer returns to the honest unset
   *  without inventing a replacement. The select's empty option is its own
   *  clear, so only the card groups and the slider carry this. */
  function clearButton(field: MessageKey, clear: () => void) {
    return (
      <button
        type="button"
        onClick={() => {
          if (busy) return;
          clear();
        }}
        aria-label={t("settings.atelier.clearField", { field: t(field) })}
        className={`rounded px-1.5 py-0.5 text-[11px] text-muted transition-colors hover:bg-surface-container hover:text-foreground ${FOCUS}`}
      >
        {t("settings.atelier.clear")}
      </button>
    );
  }

  const canonName = canon === null ? undefined : CANON_NAMES[canon];
  // The backend keeps dramatic_form a free string; a stored answer outside
  // the five registry ids still gets its own option, so it is visible and
  // clearable instead of reading as "no form".
  const customForm =
    form !== null && form !== "" && !FORMS.some((entry) => entry.id === form) ? form : null;

  return (
    <section aria-labelledby="settings-atelier-heading" className="space-y-6 pt-2">
      <div className="flex items-baseline justify-between border-b border-border pb-2.5">
        <div>
          <h2 id="settings-atelier-heading" className={`${SERIF} text-title font-normal text-foreground`}>
            {t("settings.atelier.heading")}
          </h2>
          <p className="mt-0.5 max-w-2xl text-meta text-muted">{t("settings.atelier.sub")}</p>
        </div>
        {dirty && (
          <span className="inline-flex items-center gap-1.5 rounded-full bg-primary/10 px-2.5 py-0.5 text-[11px] font-medium text-primary">
            <span aria-hidden="true" className="h-1.5 w-1.5 animate-pulse rounded-full bg-primary" />
            {t("settings.atelier.dirty")}
          </span>
        )}
      </div>

      <form
        aria-label={t("settings.atelier.heading")}
        onSubmit={(event) => {
          event.preventDefault();
          save();
        }}
        className="space-y-6 rounded-lg border border-border bg-card p-6 shadow-sm"
      >
        {/* Feld: Autorentyp — three cards, none marked while unset. */}
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <span
              id="settings-atelier-typology-label"
              className="block text-eyebrow font-semibold uppercase tracking-wider text-foreground"
            >
              {t("settings.atelier.typology.label")}
            </span>
            {typology !== null &&
              clearButton("settings.atelier.typology.label", () => {
                setTypology(null);
                setFocusAfterClear("typology");
              })}
          </div>
          <div
            role="radiogroup"
            aria-labelledby="settings-atelier-typology-label"
            className="grid grid-cols-1 gap-3 md:grid-cols-3"
          >
            {TYPOLOGIES.map((entry, at) => {
              const selected = typology === entry.id;
              return (
                <label
                  key={entry.id}
                  className={`relative flex cursor-pointer flex-col gap-1 rounded-lg border p-3.5 transition-colors has-[:focus-visible]:outline-hidden has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-focus ${
                    selected
                      ? "border-primary bg-surface-container shadow-sm"
                      : "border-border bg-surface-container-lowest hover:bg-surface-container"
                  }`}
                >
                  <input
                    ref={at === 0 ? typologyFirstRef : undefined}
                    type="radio"
                    name="atelier-author-typology"
                    className="sr-only"
                    aria-label={t(entry.label)}
                    checked={selected}
                    onChange={() => {
                      if (busy) return;
                      setTypology(entry.id);
                    }}
                  />
                  <span className="flex items-center justify-between gap-2">
                    <span
                      className={`text-label font-semibold ${
                        selected ? "text-primary" : "text-foreground"
                      }`}
                    >
                      {t(entry.label)}
                    </span>
                    <span
                      aria-hidden="true"
                      className={`flex h-4 w-4 shrink-0 items-center justify-center rounded-full border ${
                        selected ? "border-primary bg-primary text-primary-foreground" : "border-border"
                      }`}
                    >
                      {selected && <Icon name="check" size={11} />}
                    </span>
                  </span>
                  <p
                    className={`text-meta leading-snug ${
                      selected ? "font-medium text-foreground" : "text-muted"
                    }`}
                  >
                    {t(entry.body)}
                  </p>
                </label>
              );
            })}
          </div>
        </div>

        {/* Feld: Dramatische Form — the empty option is the honest unset. */}
        <div className="space-y-1.5">
          <label
            htmlFor="settings-atelier-form"
            className="block text-eyebrow font-semibold uppercase tracking-wider text-foreground"
          >
            {t("settings.atelier.form.label")}
          </label>
          <div className="relative md:w-1/2">
            <select
              id="settings-atelier-form"
              name="dramatic_form"
              value={form ?? ""}
              onChange={(event) => {
                if (busy) return;
                setForm(event.target.value === "" ? null : event.target.value);
              }}
              className={`${INPUT} appearance-none pr-8`}
            >
              <option value="">{t("settings.atelier.form.none")}</option>
              {FORMS.map((entry) => (
                <option key={entry.id} value={entry.id}>
                  {t(entry.label)}
                </option>
              ))}
              {customForm !== null && (
                <option value={customForm}>
                  {t("settings.atelier.form.custom", { form: customForm })}
                </option>
              )}
            </select>
            <span className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-muted">
              <Icon name="selectChevron" size={14} />
            </span>
          </div>
        </div>

        {/* Feld: KI-Rolle — four cards, none marked while unset. */}
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <span
              id="settings-atelier-role-label"
              className="block text-eyebrow font-semibold uppercase tracking-wider text-foreground"
            >
              {t("settings.atelier.role.label")}
            </span>
            {role !== null &&
              clearButton("settings.atelier.role.label", () => {
                setRole(null);
                setFocusAfterClear("role");
              })}
          </div>
          <div
            role="radiogroup"
            aria-labelledby="settings-atelier-role-label"
            className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-4"
          >
            {ROLES.map((entry, at) => {
              const selected = role === entry.id;
              return (
                <label
                  key={entry.id}
                  className={`relative cursor-pointer rounded-lg border p-2.5 transition-colors has-[:focus-visible]:outline-hidden has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-focus ${
                    selected
                      ? "border-primary bg-surface-container shadow-sm"
                      : "border-border bg-surface-container-lowest hover:bg-surface-container"
                  }`}
                >
                  <input
                    ref={at === 0 ? roleFirstRef : undefined}
                    type="radio"
                    name="atelier-ai-role"
                    className="sr-only"
                    aria-label={t(entry.label)}
                    checked={selected}
                    onChange={() => {
                      if (busy) return;
                      setRole(entry.id);
                    }}
                  />
                  <span className="mb-0.5 flex items-center justify-between gap-1">
                    <span
                      className={`text-label font-semibold ${
                        selected ? "text-primary" : "text-foreground"
                      }`}
                    >
                      {t(entry.label)}
                    </span>
                    {selected && (
                      <span aria-hidden="true" className="shrink-0 text-primary">
                        <Icon name="check" size={13} />
                      </span>
                    )}
                  </span>
                  <span
                    className={`block text-meta leading-snug ${
                      selected ? "font-medium text-foreground" : "text-muted"
                    }`}
                  >
                    {t(entry.meta)}
                  </span>
                </label>
              );
            })}
          </div>
        </div>

        {/* Feld: Kanon-Strenge — the one-to-five track, its named stops, and
            the unset badge that claims no level until the writer moves it. */}
        <div className="space-y-3 rounded-lg border border-border bg-surface-container-lowest p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <label
                htmlFor="settings-atelier-canon"
                className="block text-label font-semibold text-foreground"
              >
                {t("settings.atelier.canon.label")}
              </label>
              <p className="text-meta text-muted">{t("settings.atelier.canon.question")}</p>
            </div>
            <div className="flex items-center gap-2">
              <span className="inline-flex items-center rounded border border-border bg-surface-container px-2.5 py-0.5 text-meta font-semibold text-primary">
                {canon === null
                  ? t("settings.atelier.canon.unset")
                  : canonName !== undefined
                    ? t("settings.atelier.canon.badgeNamed", { n: canon, name: t(canonName) })
                    : t("settings.atelier.canon.badge", { n: canon })}
              </span>
              {canon !== null &&
                clearButton("settings.atelier.canon.label", () => {
                  setCanon(null);
                  setFocusAfterClear("canon");
                })}
            </div>
          </div>
          <div className="space-y-1.5 pt-1">
            <input
              ref={canonRef}
              id="settings-atelier-canon"
              name="canon_strictness"
              type="range"
              min={1}
              max={5}
              step={1}
              value={canon ?? CANON_REST}
              aria-valuetext={
                canon === null
                  ? t("settings.atelier.canon.unset")
                  : canonName !== undefined
                    ? t("settings.atelier.canon.badgeNamed", { n: canon, name: t(canonName) })
                    : t("settings.atelier.canon.badge", { n: canon })
              }
              // The resting thumb is level 3; from unset, the first pointer
              // gesture commits it instead of seeking away. The first arrow is
              // the keyboard's same one gesture; later arrows move natively.
              onPointerDown={() => {
                if (busy) return;
                if (canon === null) setCanon(CANON_REST);
              }}
              onKeyDown={(event) => {
                if (busy) return;
                if (
                  canon === null &&
                  (event.key === "ArrowLeft" ||
                    event.key === "ArrowRight" ||
                    event.key === "ArrowUp" ||
                    event.key === "ArrowDown")
                ) {
                  event.preventDefault();
                  setCanon(CANON_REST);
                }
              }}
              onChange={(event) => {
                if (busy) return;
                setCanon(Number(event.target.value));
              }}
              className={`h-2 w-full cursor-pointer accent-primary ${FOCUS}`}
            />
            <div className="flex justify-between gap-2 px-0.5 text-meta text-muted">
              <span>{t("settings.atelier.canon.stop1")}</span>
              <span className="hidden sm:inline">{t("settings.atelier.canon.stop3")}</span>
              <span className="text-right">{t("settings.atelier.canon.stop5")}</span>
            </div>
          </div>
        </div>

        {/* The refusal faces: answers stay, the retry re-runs the ask. */}
        {error !== null && (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-2 rounded border border-danger/40 bg-panel px-3 py-2"
          >
            <p className="text-meta text-danger">
              {error.status === 422 ? t("settings.atelier.refused") : t("settings.atelier.error")}
            </p>
            <button
              type="button"
              disabled={busy}
              onClick={save}
              className={`rounded border border-border bg-surface-container-low px-3 py-1.5 text-meta font-medium text-foreground transition-colors hover:bg-surface-container ${FOCUS} ${busy ? "cursor-not-allowed opacity-50" : ""}`}
            >
              {t("settings.atelier.retry")}
            </button>
          </div>
        )}

        {/* The footer: the override note, then Verwerfen / Speichern. */}
        <div className="flex flex-col justify-between gap-4 border-t border-rule pt-4 sm:flex-row sm:items-center">
          <div className="flex items-center gap-2 text-meta text-muted">
            <span className="shrink-0 text-primary">
              <Icon name="info" size={16} />
            </span>
            <span>{t("settings.atelier.note")}</span>
          </div>
          <div className="flex items-center gap-3 self-end sm:self-auto">
            <button
              type="button"
              disabled={busy}
              onClick={discard}
              className={`rounded px-4 py-2 text-meta font-medium text-muted transition-colors hover:bg-surface-container hover:text-foreground ${FOCUS} ${busy ? "cursor-not-allowed opacity-50" : ""}`}
            >
              {t("settings.atelier.discard")}
            </button>
            <button
              type="submit"
              disabled={busy || !dirty}
              className={`rounded bg-primary px-4 py-2 text-meta font-semibold text-primary-foreground shadow-sm transition-all hover:opacity-95 ${FOCUS} ${busy || !dirty ? "cursor-not-allowed opacity-60" : ""}`}
            >
              {busy ? t("settings.atelier.saving") : t("settings.atelier.save")}
            </button>
          </div>
        </div>
      </form>
    </section>
  );
}
