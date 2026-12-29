/**
 * The book-settings dialog (W4 Task 19; the atelier retired W7 Task 4) —
 * the round's dedicated `workspace-book-settings` draft ported onto the
 * shell's tokens: the modal over the scrimmed workspace, four sections
 * (book & metadata, status & target, the KI partner family, the series
 * context), the pinned header (the book's own chip) and footer (the
 * inheritance note — these answers apply to this book, new books inherit
 * the atelier standard — beside Abbrechen and Speichern).
 *
 * The fields read the REAL rows: the novel (metadata, status, target, the
 * four wizard answers, the series link) and the user's series list — the
 * settings row left with the atelier section (the owner's W7 ruling: the
 * row's home is /settings, no duplicate surface survives). Where the
 * section stood, a slim door routes to /settings at the profile section's
 * address, held while edits stand like every close path. Speichern
 * carries the DIFF alone — the novel PATCH's `model_fields_set` contract
 * mirrored field by field, a carried null the honest clear. A pristine
 * save closes without a wire ask. The series create lands inline (the
 * row exists once the POST lands; the link rides the save).
 *
 * The dirty-state rule is the tree dialogs' own (the whole-branch
 * review's ruling): any typed change holds the scrim/Escape and the
 * Fertig cross; only Abbrechen and Speichern answer while edits stand.
 * The keyboard discipline rides the shell's one home (@shell/ui/
 * modalKeys, #895). Focus lands on the title field; every close returns
 * it to the opener (the identity card's door).
 *
 * Honest readings of the draft (the report lists them): the genre pills
 * are the canonical five the new-book dialog binds (the draft's mock
 * names are draft data; a free-text genre part rides the remainder, never
 * silently dropped); the volume is the integer the column stores (the
 * draft's „I" is a mock face — the shelf speaks the number); the dramatic
 * form select is the wizard's five-form vocabulary plus the book's own
 * stored tag when it names a form outside them (the draft overlooks the
 * fourth wizard field — the established pattern applies); the series
 * note keeps the standalone sentence and drops the lore-sharing claim no
 * row backs yet; the canon badge names the three drafted stops (1/3/5),
 * the between-stops carry the number alone. The target input opens on
 * the locale's grouped figure and answers to the column's full bounds —
 * „beliebig wählbar", the shelf ledger's row 10.
 */

import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";

import { useNavigate } from "@tanstack/react-router";
import type { UseQueryResult } from "@tanstack/react-query";

import type { Novel, NovelChanges, Series } from "@shell/lib/api/client";
import { localeOrder } from "@shell/lib/generated/catalogs";
import { useTranslation, type MessageKey } from "@shell/lib/i18n";
import { queryClient } from "@shell/lib/query";
import { Button } from "@shell/ui/button";
import { Icon, type IconName } from "@shell/ui/icons";
import { FieldShell, Input, inputFace } from "@shell/ui/input";
import { useEscapeRefusal } from "@shell/ui/modalKeys";
import { Dialog } from "@shell/ui/dialog";
import { Select } from "@shell/ui/select";

import {
  formatGoalInput,
  genreFromBaseline,
  genresFromNovel,
  joinGenresWithRest,
  novelBaseline,
  parseVolume,
  parseWordGoal,
  sameNovelBaseline,
  type NovelBaseline,
} from "./bookSettings";
import { GENRE_PILL_DEFS, GENRE_CAP, wordBand, wouldOverflow, type Band } from "./newBook";
import { progress } from "./shelf";
import { ErrorLine } from "./TreeDialogs";
import { canonBlockerCount, useCreateSeries, useSeriesQuery, useUpdateNovel } from "./workspace";
import { FOCUS, SERIF } from "@shell/ui/card";

/* The text fields ride the shared Input/Select primitives (Task 6, D8):
   label, hint and error wiring is primitive-owned; the one bespoke
   control (the unit-suffixed target) rides FieldShell with inputFace. */

/** The gauge's format categories — the new-book dialog's own keys, so a
 *  target bands identically on both surfaces. */
const BANDS: Record<Band, { band: MessageKey; range: MessageKey }> = {
  short: { band: "writing.shelf.dialog.band.short", range: "writing.shelf.dialog.range.short" },
  novella: { band: "writing.shelf.dialog.band.novella", range: "writing.shelf.dialog.range.novella" },
  novel: { band: "writing.shelf.dialog.band.novel", range: "writing.shelf.dialog.range.novel" },
  epic: { band: "writing.shelf.dialog.band.epic", range: "writing.shelf.dialog.range.epic" },
};

/** The three typologies — the kernel registry's keys, the draft's cards. */
const TYPOLOGIES: readonly { id: string; label: MessageKey; body: MessageKey }[] = [
  { id: "plotter", label: "writing.settings.typologyPlotterLabel", body: "writing.settings.typologyPlotterBody" },
  { id: "pantser", label: "writing.settings.typologyPantserLabel", body: "writing.settings.typologyPantserBody" },
  { id: "plantser", label: "writing.settings.typologyPlantserLabel", body: "writing.settings.typologyPlantserBody" },
];

/** The four AI roles — the kernel registry's keys, the draft's cards. */
const ROLES: readonly { id: string; label: MessageKey; meta: MessageKey }[] = [
  { id: "archivar", label: "writing.settings.roleArchivarLabel", meta: "writing.settings.roleArchivarMeta" },
  { id: "coautor", label: "writing.settings.roleCoautorLabel", meta: "writing.settings.roleCoautorMeta" },
  { id: "lektor", label: "writing.settings.roleLektorLabel", meta: "writing.settings.roleLektorMeta" },
  { id: "sparring", label: "writing.settings.roleSparringLabel", meta: "writing.settings.roleSparringMeta" },
];

/** The five dramatic forms — the wizard registry's vocabulary, re-keyed
 *  into this catalog (rule 1: no cross-capability import; the dialog's
 *  own words, the same ids the backend binds). The draft overlooks the
 *  field; the select is the established pattern's honest extension. */
const FORMS: readonly { id: string; label: MessageKey }[] = [
  { id: "three-act", label: "writing.settings.formThreeAct" },
  { id: "heros-journey", label: "writing.settings.formHerosJourney" },
  { id: "seven-point", label: "writing.settings.formSevenPoint" },
  { id: "five-act", label: "writing.settings.formFiveAct" },
  { id: "save-the-cat", label: "writing.settings.formSaveTheCat" },
];

/** The canon's three named stops — the draft's own labels; the between
 *  stops (2/4) carry the number alone, never an invented name. */
const CANON_NAMES: Record<number, MessageKey> = {
  1: "writing.settings.canonFree",
  3: "writing.settings.canonBalanced",
  5: "writing.settings.canonStrict",
};

/** The status vocabulary — the shelf pill's own keys. */
const STATUSES: readonly { id: string; label: MessageKey }[] = [
  { id: "draft", label: "writing.shelf.status.draft" },
  { id: "revision", label: "writing.shelf.status.revision" },
  { id: "final", label: "writing.shelf.status.final" },
];

/** The radio groups' keyboard contract, the wizard's: arrows cycle and
 *  wrap, Home/End jump to the ends, Space/Enter select; the move selects
 *  and focuses. */
function radioKey<T extends string>(
  event: KeyboardEvent<HTMLElement>,
  order: readonly T[],
  at: number,
  choose: (id: T) => void,
  refs: { current: Partial<Record<T, HTMLElement | null>> },
) {
  const span = order.length;
  let next: number;
  if (event.key === "ArrowRight" || event.key === "ArrowDown") next = (at + 1) % span;
  else if (event.key === "ArrowLeft" || event.key === "ArrowUp") next = (at - 1 + span) % span;
  else if (event.key === "Home") next = 0;
  else if (event.key === "End") next = span - 1;
  else if (event.key === " " || event.key === "Enter") next = at;
  else return;
  event.preventDefault();
  const id = order[next];
  if (id === undefined) return;
  choose(id);
  refs.current[id]?.focus();
}

/** One section's head — the draft's icon + title left, eyebrow right. */
function SectionHead({ icon, title, eyebrow }: { icon: IconName; title: string; eyebrow: string }) {
  return (
    <div className="flex items-center justify-between gap-2">
      <div className="flex items-center gap-2">
        <span className="text-primary">
          <Icon name={icon} size={17} />
        </span>
        <h3 className="text-emph font-semibold text-foreground">{title}</h3>
      </div>
      <span className="text-eyebrow font-semibold uppercase tracking-wider text-muted">{eyebrow}</span>
    </div>
  );
}

/** The segmented radiogroup — language and status, the draft's faces. */
function Segment({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: readonly { id: string; label: string }[];
  value: string | null;
  onChange: (id: string) => void;
}) {
  const labelId = useId();
  const refs = useRef<Partial<Record<string, HTMLElement | null>>>({});
  const order = options.map((option) => option.id);
  return (
    <div>
      <span id={labelId} className="mb-1.5 block text-label font-medium text-foreground">
        {label}
      </span>
      <div
        role="radiogroup"
        aria-labelledby={labelId}
        className="grid w-full grid-cols-3 gap-0.5 rounded-[var(--radius-sm)] border border-border bg-surface-container p-0.5"
      >
        {options.map((option, at) => {
          const selected = value === option.id;
          return (
            // The cell is its radio's label (the settings page's language cards
            // pattern): the visible text names the sr-only input, radioKey keeps the contract.
            <label
              key={option.id}
              title={option.label}
              className={`relative block min-w-0 truncate text-center rounded-[var(--radius-sm)] py-1.5 text-label transition-colors has-[:focus-visible]:outline-hidden has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-focus ${
                selected
                  ? "bg-primary font-semibold text-primary-foreground shadow-card"
                  : "text-muted hover:text-foreground"
              }`}
            >
              <input
                type="radio"
                name={labelId}
                value={option.id}
                checked={selected}
                onChange={() => onChange(option.id)}
                tabIndex={selected || (value === null && at === 0) ? 0 : -1}
                ref={(node) => {
                  refs.current[option.id] = node;
                }}
                onKeyDown={(event) => radioKey(event, order, at, onChange, refs)}
                className="absolute inset-0 m-0 h-full w-full cursor-default appearance-none opacity-0"
              />
              {option.label}
            </label>
          );
        })}
      </div>
    </div>
  );
}

/** The loading face — the series list is the dialog's first ask (the
 *  settings row left with the atelier section); the panel stands labelled
 *  and busy until it settles, then the form mounts on the real values. */
function LoadingPanel() {
  const t = useTranslation();
  const headingId = useId();
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4 backdrop-blur-[1px]">
      <div
        role="dialog"
        aria-modal="true"
        aria-busy="true"
        aria-labelledby={headingId}
        className="w-full max-w-sm rounded-[var(--radius-control)] border border-border bg-panel p-6 text-center shadow-overlay"
      >
        <h2 id={headingId} className={`${SERIF} text-body font-semibold text-foreground`}>
          {t("writing.settings.title")}
        </h2>
        <p role="status" className="mt-2 text-meta text-muted">
          {t("writing.settings.loading")}
        </p>
      </div>
    </div>
  );
}

export function BookSettings({
  novel,
  openerId,
  onClose,
}: {
  novel: Novel;
  openerId: string;
  onClose: () => void;
}) {
  const series = useSeriesQuery();
  // The form mounts once the read settles — its state initializers read
  // the real rows, never a guessed baseline. A series refusal still
  // mounts the form (the section answers honestly with its retry).
  if (series.isPending) return <LoadingPanel />;
  return (
    <SettingsForm novel={novel} series={series} openerId={openerId} onClose={onClose} />
  );
}

function SettingsForm({
  novel,
  series,
  openerId,
  onClose,
}: {
  novel: Novel;
  series: UseQueryResult<Series[]>;
  openerId: string;
  onClose: () => void;
}) {
  const t = useTranslation();
  const navigate = useNavigate();

  // --- The answers, transient against the stored baseline ---------------
  // The stored answers are FROZEN at mount (#1360): the dirty rule and the
  // save diff measure against this snapshot, never the live `novel` prop.
  // The workspace keeps refetching the row under the open dialog; a save's
  // refetch landing after a reopen used to move the comparison side while
  // the form state stayed at its seed — forever dirty, every clean-only
  // door dead. A late row is adopted below, only while the draft is clean.
  const [baseline, setBaseline] = useState<NovelBaseline>(() => novelBaseline(novel));
  const genreSplit = genresFromNovel(baseline.genre);
  const [title, setTitle] = useState(baseline.title);
  const [author, setAuthor] = useState(baseline.author ?? "");
  const [pills, setPills] = useState<readonly string[]>(genreSplit.pills);
  // A free-text genre part no pill names rides verbatim — a save never
  // silently drops what the pills cannot show.
  const [genreRest, setGenreRest] = useState(genreSplit.rest);
  const [language, setLanguage] = useState<string | null>(baseline.language);
  const [blurb, setBlurb] = useState(baseline.blurb ?? "");
  const [status, setStatus] = useState<string | null>(baseline.status);
  const [targetRaw, setTargetRaw] = useState(formatGoalInput(baseline.target_words));
  const [typology, setTypology] = useState<string | null>(baseline.author_typology);
  const [form, setForm] = useState(baseline.dramatic_form ?? "");
  const [role, setRole] = useState<string | null>(baseline.ai_role);
  const [canon, setCanon] = useState<number | null>(baseline.canon_strictness);
  const [seriesId, setSeriesId] = useState<string | null>(novel.series_id ?? null);
  // The series-voice opt-out (Contract 2.6 Task 5): seeded from the
  // frozen baseline like every other answer; the switch stands in
  // section 4 and rides the PATCH only when it moves.
  const [inheritVoice, setInheritVoice] = useState(baseline.inherit_series_voice);
  // The link's baseline — the select's value at mount (or the adoption
  // below when the list arrives late). The diff compares against it, so
  // a late list never reads as a typed change.
  const seriesBaseline = useRef(seriesId);
  const seriesTouched = useRef(false);
  const [volumeRaw, setVolumeRaw] = useState(
    baseline.series_volume != null ? String(baseline.series_volume) : "",
  );

  // The link binds by the novel's own series_id (NovelRead carries it
  // since Contract 2.6): adopt a refetched link until the writer touches
  // the select — then the choice is theirs alone. A series renamed
  // elsewhere keeps the link, because the id never moved.
  useEffect(() => {
    if (seriesTouched.current) return;
    const resolved = novel.series_id ?? null;
    seriesBaseline.current = resolved;
    setSeriesId(resolved);
  }, [novel.series_id]);

  // --- The inline series create -----------------------------------------
  const [creating, setCreating] = useState(false);
  const [newName, setNewName] = useState("");
  // The create's refusal face: the duplicate name (409) speaks its own
  // note, every other refusal the family's loss-free line.
  const [createError, setCreateError] = useState<null | "duplicate" | "failed">(null);
  const createSeries = useCreateSeries();

  // --- The save ----------------------------------------------------------
  const updateNovel = useUpdateNovel(novel.id);
  const busy = updateNovel.isPending || createSeries.isPending;
  const [error, setError] = useState(false);
  const [unlinkBlockedCount, setUnlinkBlockedCount] = useState<number | null>(null);
  const [fieldErrors, setFieldErrors] = useState<{ title?: boolean; target?: boolean; volume?: boolean }>({});

  const targetValue = parseWordGoal(targetRaw);
  const volumeValue = parseVolume(volumeRaw);
  const genreValue = joinGenresWithRest(pills, genreRest);
  const baselineGenre = genreFromBaseline(baseline);

  const dirty =
    title !== baseline.title ||
    author !== (baseline.author ?? "") ||
    genreValue !== baselineGenre ||
    language !== baseline.language ||
    blurb !== (baseline.blurb ?? "") ||
    status !== baseline.status ||
    targetValue !== baseline.target_words ||
    typology !== baseline.author_typology ||
    (form === "" ? null : form) !== baseline.dramatic_form ||
    role !== baseline.ai_role ||
    canon !== baseline.canon_strictness ||
    seriesId !== seriesBaseline.current ||
    inheritVoice !== baseline.inherit_series_voice ||
    (seriesId !== null && volumeValue !== baseline.series_volume);

  // A refetch that lands while the dialog stands (#1360): adopt the newer
  // row into the snapshot and the answers ONLY while the draft still reads
  // clean against the old snapshot — the UpdatesSection pattern. A typed
  // answer stands; once the writer returns it to clean, the next render
  // adopts the row the server settled on.
  const arriving = novelBaseline(novel);
  if (!sameNovelBaseline(arriving, baseline) && !dirty) {
    const nextGenre = genresFromNovel(arriving.genre);
    setBaseline(arriving);
    setTitle(arriving.title);
    setAuthor(arriving.author ?? "");
    setPills(nextGenre.pills);
    setGenreRest(nextGenre.rest);
    setLanguage(arriving.language);
    setBlurb(arriving.blurb ?? "");
    setStatus(arriving.status);
    setTargetRaw(formatGoalInput(arriving.target_words));
    setTypology(arriving.author_typology);
    setForm(arriving.dramatic_form ?? "");
    setRole(arriving.ai_role);
    setCanon(arriving.canon_strictness);
    setVolumeRaw(arriving.series_volume != null ? String(arriving.series_volume) : "");
    seriesBaseline.current = arriving.series_id;
    seriesTouched.current = false;
    setSeriesId(arriving.series_id);
    setInheritVoice(arriving.inherit_series_voice);
  }

  const titleRef = useRef<HTMLInputElement | null>(null);
  const headingId = useId();
  const typologyRefs = useRef<Partial<Record<string, HTMLElement | null>>>({});
  const roleRefs = useRef<Partial<Record<string, HTMLElement | null>>>({});

  // The shared Dialog lands focus on the title field and returns it to
  // the opener (the identity card's door); the form only holds the page
  // behind the scrim still, leaving with the dialog.
  useEffect(() => {
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = previous;
    };
  }, []);

  // The settings' Escape hold (#1024): a running write or standing answers
  // speak the reason instead of holding the key silently.
  const escapeRefusal = useEscapeRefusal(busy, dirty);

  /** The one save: validate, build the diff, ride the novel PATCH, close
   *  on success. A refusal keeps every answer and stands the family's
   *  error line — the retry re-runs this very ask. */
  async function save() {
    const errors: typeof fieldErrors = {};
    if (title.trim() === "") errors.title = true;
    if (targetValue === "invalid") errors.target = true;
    if (seriesId !== null && volumeValue === "invalid") errors.volume = true;
    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) return;
    // Past the guard the answers are numbers or the honest unset — the
    // "invalid" face returned above (the type narrowing the guard earns).
    const target = targetValue as number | null;
    const volume = volumeValue as number | null;

    // The diff is measured against the FROZEN baseline, the answers the
    // writer actually edited from — never the live prop a refetch may have
    // moved under a dirty draft (#1360).
    const changes: NovelChanges = {};
    const trimmedTitle = title.trim();
    if (trimmedTitle !== baseline.title) changes.title = trimmedTitle;
    const trimmedAuthor = author.trim() === "" ? null : author.trim();
    if (trimmedAuthor !== baseline.author) changes.author = trimmedAuthor;
    if (genreValue !== baselineGenre) changes.genre = genreValue;
    if (language !== baseline.language) changes.language = language;
    const trimmedBlurb = blurb.trim() === "" ? null : blurb.trim();
    if (trimmedBlurb !== baseline.blurb) changes.blurb = trimmedBlurb;
    if (status !== baseline.status) changes.status = status;
    if (target !== baseline.target_words) changes.target_words = target;
    if (typology !== baseline.author_typology) changes.author_typology = typology;
    const formValue = form === "" ? null : form;
    if (formValue !== baseline.dramatic_form) changes.dramatic_form = formValue;
    if (role !== baseline.ai_role) changes.ai_role = role;
    if (canon !== baseline.canon_strictness) changes.canon_strictness = canon;
    if (seriesId !== seriesBaseline.current) {
      changes.series_id = seriesId;
      // Leaving a series takes the volume with it — the number belongs
      // to the link (the service's own rule, mirrored).
      if (seriesId === null) changes.series_volume = null;
      else if (volume !== baseline.series_volume) changes.series_volume = volume;
    } else if (seriesId !== null && volume !== baseline.series_volume) {
      changes.series_volume = volume;
    }
    if (inheritVoice !== baseline.inherit_series_voice) {
      changes.inherit_series_voice = inheritVoice;
    }

    // Nothing carried is no write — the pristine save closes honestly.
    if (Object.keys(changes).length === 0) {
      onClose();
      return;
    }
    setError(false);
    setUnlinkBlockedCount(null);
    try {
      await updateNovel.mutateAsync(changes);
      onClose();
    } catch (failure) {
      // A canon-blocked unlink names its blockers (the 409 body's shape);
      // every other refusal - the duplicate volume included - keeps the
      // family's honest generic line below.
      const blocked = canonBlockerCount(failure);
      if (blocked > 0) setUnlinkBlockedCount(blocked);
      else setError(true);
    }
  }

  function submitSeries() {
    const name = newName.trim();
    if (name === "" || createSeries.isPending) return;
    setCreateError(null);
    createSeries.mutate(
      { title: name },
      {
        onSuccess: (row) => {
          // The fresh row stands in the select at once — the cache carries
          // it until the invalidated list refetch lands the server's truth.
          queryClient.setQueryData<Series[]>(["series"], (old) => [...(old ?? []), row]);
          seriesTouched.current = true;
          setSeriesId(row.id);
          setCreating(false);
          setNewName("");
          setCreateError(null);
        },
        onError: (failure) =>
          setCreateError((failure as { status?: number }).status === 409 ? "duplicate" : "failed"),
      },
    );
  }

  const capBlocked = GENRE_PILL_DEFS.some(
    (pill) => !pills.includes(pill.value) && wouldOverflow(pills, pill.value),
  );
  const targetProgress = targetValue !== "invalid" ? progress(novel.word_count, targetValue) : null;
  const band = targetValue !== "invalid" && targetValue !== null ? wordBand(targetValue) : null;
  const canonName = canon !== null ? CANON_NAMES[canon] : undefined;
  const seriesOptions = series.data ?? [];
  // The registry's codes, plus the book's own stored tag when the list does
  // not carry it: a language the dialog cannot otherwise show (a manuscript
  // saved as `ja` or `pt-BR`) stays visible, selected and reachable from the
  // keyboard. The extra option is derived from the value, so it goes as soon
  // as a listed language replaces it.
  const languageOptions = [
    ...localeOrder.map((code) => ({ id: code, label: code.toUpperCase() })),
    ...(language !== null && !(localeOrder as readonly string[]).includes(language)
      ? [{ id: language, label: language.toUpperCase() }]
      : []),
  ];

  // The pinned footer (the Dialog footer slot) — the inheritance note
  // (these answers are this book's overrides), the error line above the
  // actions, Abbrechen and Speichern. The pair already rides the shared
  // Button at md; only the save's busy swap becomes busyLabel (the
  // check icon drops while busy).
  const footerNode = (
    <div className="shrink-0 border-t border-border bg-panel">
      {unlinkBlockedCount !== null && (
        <div className="px-7 pt-3">
          <ErrorLine
            message={t("writing.settings.seriesUnlinkBlocked", { count: unlinkBlockedCount })}
            onRetry={() => void save()}
          />
        </div>
      )}
      {unlinkBlockedCount === null && error && (
        <div className="px-7 pt-3">
          <ErrorLine message={t("writing.settings.error")} onRetry={() => void save()} />
        </div>
      )}
      <footer className="flex flex-col items-center justify-between gap-3 px-7 py-4 sm:flex-row">
        <div className="flex items-center gap-2 text-meta text-muted">
          <span className="text-primary">
            <Icon name="spark" size={15} />
          </span>
          <span>{t("writing.settings.inheritance")}</span>
        </div>
        <div className="flex w-full items-center justify-end gap-3 sm:w-auto">
          <Button variant="secondary" size="md" disabled={busy} onClick={onClose}>
            {t("writing.workspace.crud.cancel")}
          </Button>
          <Button
            variant="primary"
            size="md"
            busy={busy}
            busyLabel={t("writing.settings.busy")}
            onClick={() => void save()}
          >
            <Icon name="check" size={14} />
            {t("writing.workspace.crud.save")}
          </Button>
        </div>
      </footer>
    </div>
  );

  // The shared Dialog shell (Issue #1397 Task 8), pinned layout and
  // loaded face only — the loading variant renders its bespoke
  // LoadingPanel above without mounting a Dialog (spec §4: it binds no
  // keys). Panel/header strings verbatim plus the sanctioned overscroll
  // gain; the header block (tune chip, title, book chip, subtitle)
  // rides as the caller's heading node so the face stays byte-identical,
  // and the Fertig cross is the Dialog cross wearing the bespoke door
  // string and composite node, held while busy or dirty. The Escape
  // hold sits on the panel's fixed axis between header and scrolling
  // body (the pinned children wrapper pads only horizontally, so the
  // notice never lives inside the scroll region, #1024); the scrolling
  // body cancels that padding with -mx-7 so its own p-7 geometry and
  // edge scrollbar stay byte-identical.
  return (
    <Dialog
      layout="pinned"
      heading={
        <div className="flex min-w-0 items-center gap-3">
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-[var(--radius-sm)] border border-border bg-surface-container text-primary">
            <Icon name="tune" size={16} />
          </div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2.5">
              <h2 id={headingId} className="text-title font-semibold text-foreground">
                {t("writing.settings.title")}
              </h2>
              <span className={`${SERIF} inline-flex max-w-[220px] items-center gap-1.5 rounded-full border border-border bg-surface-container px-2.5 py-0.5 text-meta italic text-primary`}>
                <span aria-hidden="true" className="h-1.5 w-1.5 shrink-0 rounded-full bg-primary" />
                <span className="truncate" title={novel.title}>{novel.title}</span>
              </span>
            </div>
            <p className="mt-0.5 truncate text-meta text-muted">{t("writing.settings.subtitle")}</p>
          </div>
        </div>
      }
      headingId={headingId}
      closeLabel={`${t("writing.settings.close")} (${t("writing.workspace.crud.close")})`}
      closeDisabled={busy || dirty}
      closeContent={
        <>
          {t("writing.settings.close")}
          <Icon name="cross" size={13} />
        </>
      }
      crossClassName={`flex shrink-0 items-center gap-2 rounded-[var(--radius-sm)] border border-border bg-surface-container-lowest px-3 py-1.5 text-label text-muted transition-colors hover:bg-surface-container hover:text-foreground ${FOCUS} ${busy || dirty ? "cursor-not-allowed opacity-50" : ""}`}
      headerClassName="flex shrink-0 items-center justify-between gap-3 border-b border-border bg-panel px-7 py-4"
      panelClassName="flex max-h-[calc(100vh-2rem)] w-full max-w-5xl flex-col overflow-hidden rounded-[var(--radius-surface)] border border-border bg-surface-container-low shadow-overlay [overscroll-behavior:contain]"
      childrenClassName="flex min-h-0 flex-1 flex-col px-7"
      footerClassName=""
      footer={footerNode}
      scrimDismiss={!busy && !dirty}
      {...(escapeRefusal !== undefined ? { refusal: escapeRefusal } : {})}
      openerId={openerId}
      onClose={onClose}
      initialFocusRef={titleRef}
    >
        {/* The scrolling body — the five sections, the draft's divide. */}
        <div className="flex-1 space-y-7 overflow-y-auto p-7 [scrollbar-color:var(--color-outline-variant)_transparent] [scrollbar-width:thin] -mx-7">
          {/* 1. Buch & Metadaten */}
          <section className="space-y-4">
            <SectionHead icon="menuBook" title={t("writing.settings.book.heading")} eyebrow={t("writing.settings.book.eyebrow")} />
            <div className="grid grid-cols-1 gap-4 md:grid-cols-12">
              <div className="md:col-span-7">
                <Input
                  id={`${headingId}-title`}
                  label={t("writing.settings.titleLabel")}
                  {...(fieldErrors.title ? { error: t("writing.settings.titleRequired") } : {})}
                  ref={(el) => {
                    titleRef.current = el instanceof HTMLInputElement ? el : null;
                  }}
                  type="text"
                  maxLength={200}
                  value={title}
                  onChange={(event) => setTitle(event.target.value)}
                  className={`${SERIF} text-lg text-primary`}
                />
              </div>
              <div className="md:col-span-5">
                <Input
                  id={`${headingId}-author`}
                  label={t("writing.settings.authorLabel")}
                  hint={t("writing.settings.authorNote")}
                  type="text"
                  maxLength={200}
                  value={author}
                  onChange={(event) => setAuthor(event.target.value)}
                />
              </div>
              <div className="md:col-span-8">
                <span id={`${headingId}-genre`} className="mb-1.5 block text-label font-medium text-foreground">
                  {t("writing.settings.genreLabel")}
                </span>
                <fieldset aria-labelledby={`${headingId}-genre`} className="min-w-0 flex flex-wrap gap-2">
                  {GENRE_PILL_DEFS.map((pill) => {
                    const selected = pills.includes(pill.value);
                    const blocked = !selected && wouldOverflow(pills, pill.value);
                    return (
                      <button
                        key={pill.value}
                        type="button"
                        aria-pressed={selected}
                        disabled={blocked}
                        onClick={() =>
                          setPills((previous) =>
                            previous.includes(pill.value)
                              ? previous.filter((value) => value !== pill.value)
                              : [...previous, pill.value],
                          )
                        }
                        className={
                          selected
                            ? `inline-flex items-center gap-1.5 rounded-[var(--radius-sm)] border border-primary bg-primary px-3 py-1 text-label font-medium text-primary-foreground shadow-card ${FOCUS}`
                            : blocked
                              ? "cursor-not-allowed rounded-[var(--radius-sm)] border border-border bg-surface-container-lowest px-3 py-1 text-label text-muted opacity-50"
                              : `rounded-[var(--radius-sm)] border border-border bg-surface-container-lowest px-3 py-1 text-label text-muted transition-colors hover:bg-surface-container hover:text-foreground ${FOCUS}`
                        }
                      >
                        {selected && <Icon name="check" size={13} />}
                        {t(pill.key)}
                      </button>
                    );
                  })}
                </fieldset>
                {capBlocked && (
                  <p className="mt-1 text-meta text-muted">
                    {t("writing.shelf.dialog.genreCapNote", { cap: GENRE_CAP })}
                  </p>
                )}
              </div>
              <div className="md:col-span-4">
                <Segment
                  label={t("writing.settings.languageLabel")}
                  options={languageOptions}
                  value={language}
                  onChange={setLanguage}
                />
              </div>
              <div className="md:col-span-12">
                <Input
                  id={`${headingId}-blurb`}
                  label={t("writing.settings.blurbLabel")}
                  hint={t("writing.settings.blurbNote")}
                  multiline
                  rows={3}
                  value={blurb}
                  onChange={(event) => setBlurb(event.target.value)}
                  className="resize-y leading-relaxed"
                />
              </div>
            </div>
          </section>

          {/* 2. Status & Zielumfang */}
          <section className="space-y-4 border-t border-rule pt-6">
            <SectionHead icon="insights" title={t("writing.settings.status.heading")} eyebrow={t("writing.settings.status.eyebrow")} />
            <div className="grid grid-cols-1 items-start gap-5 md:grid-cols-12">
              <div className="md:col-span-5">
                <Segment
                  label={t("writing.settings.statusLabel")}
                  options={STATUSES.map((entry) => ({ id: entry.id, label: t(entry.label) }))}
                  value={status}
                  onChange={setStatus}
                />
                <p className="mt-1.5 text-meta text-muted">{t("writing.settings.chapterGoalNote")}</p>
              </div>
              <div className="md:col-span-7">
                <FieldShell
                  id={`${headingId}-target`}
                  label={t("writing.settings.targetLabel")}
                  hint={t("writing.settings.targetNote")}
                  {...(fieldErrors.target ? { error: t("writing.settings.targetInvalid") } : {})}
                >
                  {(wire) => (
                    <div className="flex flex-wrap items-center gap-3">
                      <div className="relative w-44">
                        <input
                          id={wire.id}
                          aria-describedby={wire.describedBy}
                          aria-invalid={wire.invalid}
                          type="text"
                          inputMode="numeric"
                          value={targetRaw}
                          onChange={(event) => setTargetRaw(event.target.value)}
                          className={`h-9 ${inputFace} ${FOCUS} pr-16 font-mono tabular-nums ${fieldErrors.target ? "border-danger" : "border-border"}`}
                        />
                        <span className="pointer-events-none absolute right-3 top-2 text-meta text-muted">
                          {t("writing.settings.targetUnit")}
                        </span>
                      </div>
                      {band !== null && (
                        <span className="inline-flex items-center gap-2 rounded-[var(--radius-sm)] border border-border bg-surface-container-lowest px-3 py-1.5">
                          <span className="text-primary">
                            <Icon name="autoStories" size={15} />
                          </span>
                          <span className="text-meta font-medium text-foreground">
                            {t(BANDS[band].band)} ({t(BANDS[band].range)})
                          </span>
                        </span>
                      )}
                    </div>
                  )}
                </FieldShell>
                <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-surface-container">
                  {targetProgress !== null && (
                    <div
                      data-testid="settings-target-progress"
                      className="h-full bg-primary"
                      style={{ width: `${targetProgress.width}%` }}
                    />
                  )}
                </div>
                <div className="mt-1 flex justify-between text-meta text-muted">
                  {targetProgress !== null ? (
                    <>
                      <span>{t("writing.settings.targetWritten", { count: novel.word_count })}</span>
                      <span>{t("writing.settings.targetPercent", { percent: targetProgress.percent })}</span>
                    </>
                  ) : (
                    <span>{t("writing.shelf.noTarget")}</span>
                  )}
                </div>
              </div>
            </div>
          </section>

          {/* 3. KI-Partner & Kausalitäts-Engine */}
          <section className="space-y-4 border-t border-rule pt-6">
            <SectionHead icon="hub" title={t("writing.settings.ai.heading")} eyebrow={t("writing.settings.ai.eyebrow")} />
            <div>
              <span id={`${headingId}-typology`} className="mb-1.5 block text-label font-medium text-foreground">
                {t("writing.settings.typologyLabel")}
              </span>
              <div
                role="radiogroup"
                aria-labelledby={`${headingId}-typology`}
                className="grid grid-cols-1 gap-3 md:grid-cols-3"
              >
                {TYPOLOGIES.map((entry, at) => {
                  const selected = typology === entry.id;
                  return (
                    // The card is its radio's label: a click anywhere selects, the sr-only input
                    // takes the focus (the ring rides the label), and radioKey keeps the wizard's contract.
                    <label
                      key={entry.id}
                      className={`relative block cursor-pointer space-y-1 rounded-[var(--radius-sm)] border p-3 transition-colors has-[:focus-visible]:outline-hidden has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-focus ${
                        selected
                          ? "border-2 border-primary bg-surface-container"
                          : "border-border bg-surface-container-lowest hover:bg-surface-container"
                      }`}
                    >
                      <input
                        type="radio"
                        name={`${headingId}-typology`}
                        value={entry.id}
                        aria-labelledby={`${headingId}-typology-${entry.id}-label`}
                        checked={selected}
                        onChange={() => setTypology(entry.id)}
                        tabIndex={selected || (typology === null && at === 0) ? 0 : -1}
                        ref={(node) => {
                          typologyRefs.current[entry.id] = node;
                        }}
                        onKeyDown={(event) =>
                          radioKey(event, TYPOLOGIES.map((row) => row.id), at, setTypology, typologyRefs)
                        }
                        className="absolute inset-0 m-0 h-full w-full cursor-pointer appearance-none opacity-0"
                      />
                      <div className="flex items-center justify-between gap-2">
                        <span
                          id={`${headingId}-typology-${entry.id}-label`}
                          className={`text-label font-semibold ${selected ? "text-primary" : "text-foreground"}`}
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
                      </div>
                      <p className={`text-meta leading-snug ${selected ? "font-medium text-foreground" : "text-muted"}`}>
                        {t(entry.body)}
                      </p>
                    </label>
                  );
                })}
              </div>
            </div>
            <Select
              id={`${headingId}-form`}
              label={t("writing.settings.formLabel")}
              value={form}
              noneLabel={t("writing.settings.formNone")}
              options={[
                ...FORMS.map((entry) => ({ value: entry.id, label: t(entry.label) })),
                ...(form !== "" && !FORMS.some((entry) => entry.id === form)
                  ? [{ value: form, label: t("writing.settings.formCustom", { form }) }]
                  : []),
              ]}
              onChange={setForm}
              wrapperClassName="md:w-1/2"
            />
            <div>
              <span id={`${headingId}-role`} className="mb-1.5 block text-label font-medium text-foreground">
                {t("writing.settings.roleLabel")}
              </span>
              <div
                role="radiogroup"
                aria-labelledby={`${headingId}-role`}
                className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-4"
              >
                {ROLES.map((entry, at) => {
                  const selected = role === entry.id;
                  return (
                    // The card is its radio's label: a click anywhere selects, the sr-only input
                    // takes the focus (the ring rides the label), and radioKey keeps the wizard's contract.
                    <label
                      key={entry.id}
                      className={`relative block cursor-pointer rounded-[var(--radius-sm)] border p-2.5 transition-colors has-[:focus-visible]:outline-hidden has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-focus ${
                        selected
                          ? "border-2 border-primary bg-surface-container"
                          : "border-border bg-surface-container-lowest hover:bg-surface-container"
                      }`}
                    >
                      <input
                        type="radio"
                        name={`${headingId}-role`}
                        value={entry.id}
                        aria-labelledby={`${headingId}-role-${entry.id}-label`}
                        checked={selected}
                        onChange={() => setRole(entry.id)}
                        tabIndex={selected || (role === null && at === 0) ? 0 : -1}
                        ref={(node) => {
                          roleRefs.current[entry.id] = node;
                        }}
                        onKeyDown={(event) => radioKey(event, ROLES.map((row) => row.id), at, setRole, roleRefs)}
                        className="absolute inset-0 m-0 h-full w-full cursor-pointer appearance-none opacity-0"
                      />
                      <div className="mb-0.5 flex items-center justify-between gap-1">
                        <span
                          id={`${headingId}-role-${entry.id}-label`}
                          className={`text-label font-semibold ${selected ? "text-primary" : "text-foreground"}`}
                        >
                          {t(entry.label)}
                        </span>
                        {selected && (
                          <span className="shrink-0 text-primary">
                            <Icon name="check" size={13} />
                          </span>
                        )}
                      </div>
                      <p className={`text-meta leading-snug ${selected ? "font-medium text-foreground" : "text-muted"}`}>
                        {t(entry.meta)}
                      </p>
                    </label>
                  );
                })}
              </div>
            </div>
            <div className="space-y-3 rounded-[var(--radius-sm)] border border-border bg-surface-container-lowest p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <label htmlFor={`${headingId}-canon`} className="block text-label font-semibold text-foreground">
                    {t("writing.settings.canonLabel")}
                  </label>
                  <p className="text-meta text-muted">{t("writing.settings.canonQuestion")}</p>
                </div>
                <span className="inline-flex items-center rounded-[var(--radius-sm)] border border-border bg-surface-container px-2.5 py-0.5 text-meta font-semibold text-primary">
                  {canon === null
                    ? t("writing.settings.canonUnset")
                    : canonName !== undefined
                      ? t("writing.settings.canonBadgeNamed", { n: canon, name: t(canonName) })
                      : t("writing.settings.canonBadge", { n: canon })}
                </span>
              </div>
              <div className="space-y-1.5 pt-1">
                <input
                  id={`${headingId}-canon`}
                  type="range"
                  min={1}
                  max={5}
                  step={1}
                  value={canon ?? 3}
                  onChange={(event) => setCanon(Number(event.target.value))}
                  className={`h-2 w-full cursor-pointer accent-primary ${FOCUS}`}
                />
                <div className="flex justify-between gap-2 px-0.5 text-meta text-muted">
                  <span>{t("writing.settings.canonStop1")}</span>
                  <span className="hidden sm:inline">{t("writing.settings.canonStop3")}</span>
                  <span className="text-right">{t("writing.settings.canonStop5")}</span>
                </div>
              </div>
            </div>
          </section>

          {/* 4. Reihe & Serien-Kontext */}
          <section className="space-y-4 border-t border-rule pt-6">
            <SectionHead icon="bookmarkCollection" title={t("writing.settings.series.heading")} eyebrow={t("writing.settings.series.eyebrow")} />
            <div className="grid grid-cols-1 items-end gap-4 md:grid-cols-12">
              <div className="md:col-span-6">
                <Select
                  id={`${headingId}-series`}
                  label={t("writing.settings.seriesLabel")}
                  value={seriesId ?? ""}
                  noneLabel={t("writing.settings.seriesNone")}
                  options={seriesOptions.map((row) => ({ value: row.id, label: row.title }))}
                  onChange={(value) => {
                    seriesTouched.current = true;
                    const next = value === "" ? null : value;
                    setSeriesId(next);
                    // Leaving the series takes the volume's face with it.
                    if (next === null) setVolumeRaw("");
                  }}
                />
              </div>
              <div className="md:col-span-2">
                <Input
                  id={`${headingId}-volume`}
                  label={t("writing.settings.volumeLabel")}
                  {...(fieldErrors.volume ? { error: t("writing.settings.volumeInvalid") } : {})}
                  type="text"
                  inputMode="numeric"
                  disabled={seriesId === null}
                  value={volumeRaw}
                  onChange={(event) => setVolumeRaw(event.target.value)}
                  className={`text-center font-mono tabular-nums ${seriesId === null ? "cursor-not-allowed opacity-50" : ""}`}
                />
              </div>
              <div className="md:col-span-4">
                {creating ? (
                  <div className="space-y-1.5">
                    <label htmlFor={`${headingId}-new-series`} className="block text-label font-medium text-foreground">
                      {t("writing.settings.seriesCreateLabel")}
                    </label>
                    <div className="flex items-center gap-2">
                      <Input
                        id={`${headingId}-new-series`}
                        wrapperClassName="min-w-0 flex-1"
                        {...(createError
                          ? {
                              error: t(
                                createError === "duplicate"
                                  ? "writing.settings.seriesDuplicate"
                                  : "writing.settings.seriesCreateError",
                              ),
                            }
                          : {})}
                        type="text"
                        maxLength={200}
                        value={newName}
                        autoFocus
                        onChange={(event) => setNewName(event.target.value)}
                        onKeyDown={(event) => {
                          if (event.key === "Enter") {
                            event.preventDefault();
                            submitSeries();
                          }
                        }}
                      />
                      <Button
                        variant="primary"
                        size="md"
                        busy={createSeries.isPending}
                        disabled={newName.trim() === ""}
                        onClick={submitSeries}
                      >
                        {t("writing.settings.seriesCreateConfirm")}
                      </Button>
                      <Button
                        variant="secondary"
                        size="md"
                        onClick={() => {
                          setCreating(false);
                          setNewName("");
                          setCreateError(null);
                        }}
                      >
                        {t("writing.workspace.crud.cancel")}
                      </Button>
                    </div>
                  </div>
                ) : (
                  <button
                    type="button"
                    onClick={() => setCreating(true)}
                    className={`flex h-9 w-full items-center justify-center gap-1.5 rounded-[var(--radius-sm)] border border-dashed border-border bg-surface-container-lowest text-label text-muted transition-colors hover:bg-surface-container hover:text-foreground ${FOCUS}`}
                  >
                    <Icon name="plus" size={14} />
                    {t("writing.settings.seriesCreate")}
                  </button>
                )}
              </div>
              <div className="md:col-span-12">
                {series.isError ? (
                  <ErrorLine message={t("writing.settings.seriesLoadError")} onRetry={() => void series.refetch()} />
                ) : (
                  <p className="text-meta text-muted">{t("writing.settings.seriesNote")}</p>
                )}
                {seriesId !== null && (
                  <p className="mt-2">
                    {/* The canvas door held like every close path (busy or
                        dirty): leaving through here must never discard a
                        typed draft or close mid-write — the profile door's
                        rule, mirrored. */}
                    <button
                      type="button"
                      disabled={busy || dirty}
                      onClick={() => {
                        onClose();
                        void navigate({ to: "/series/$seriesId", params: { seriesId } });
                      }}
                      className={`inline-flex h-9 items-center gap-1.5 rounded-[var(--radius-sm)] border border-border bg-surface-container px-3 text-label font-medium text-primary transition-colors hover:bg-surface-container ${FOCUS} ${busy || dirty ? "cursor-not-allowed opacity-50" : ""}`}
                    >
                      {t("writing.series.open")}
                      <Icon name="arrowRight" size={14} />
                    </button>
                  </p>
                )}
              </div>
              {/* The series-voice inheritance switch (Contract 2.6
                  Task 5): while it stands, this volume's continuation
                  reads the series prompt tier behind its own row;
                  switched off, the series tier is skipped outright.
                  A standalone book has no series voice to inherit —
                  the switch rests disabled until the link stands. */}
              <div className="border-t border-rule pt-4 md:col-span-12">
                <div className="flex items-center justify-between gap-4">
                  <span
                    id={`${headingId}-inherit-label`}
                    className="text-label font-medium text-foreground"
                  >
                    {t("writing.settings.inheritSeriesVoice")}
                  </span>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={inheritVoice}
                    aria-labelledby={`${headingId}-inherit-label`}
                    disabled={seriesId === null}
                    onClick={() => setInheritVoice((value) => !value)}
                    className={`relative h-5 w-9 shrink-0 rounded-full transition-colors ${
                      inheritVoice ? "bg-cover-sepia" : "bg-surface-container-highest"
                    } ${seriesId === null ? "cursor-not-allowed opacity-50" : "cursor-pointer"} ${FOCUS}`}
                  >
                    <span
                      aria-hidden="true"
                      className={`absolute left-0.5 top-0.5 h-4 w-4 rounded-full bg-cover-sepia-ink transition-transform ${
                        inheritVoice ? "translate-x-4" : ""
                      }`}
                    />
                  </button>
                </div>
                <p className="mt-1.5 text-meta text-muted">
                  {t(
                    seriesId === null
                      ? "writing.settings.inheritSeriesVoiceStandalone"
                      : "writing.settings.inheritSeriesVoiceNote",
                  )}
                </p>
              </div>
            </div>
          </section>

          {/* 5. The profile's door (W7 Task 4) — the atelier section
              retired per the owner's ruling: the settings row's fields
              (author name, daily goal) live on /settings now, and a
              duplicate editing surface here would be the confusion the
              ruling forbids. The door routes at the profile section's
              address, held while edits stand like every close path. */}
          <section aria-label={t("writing.settings.profileDoor.label")} className="border-t border-rule pt-6">
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-[var(--radius-sm)] border border-border bg-surface-container p-4">
              <div className="flex min-w-0 items-center gap-2.5">
                <span className="shrink-0 text-primary">
                  <Icon name="person" size={17} />
                </span>
                <p className="text-label leading-snug text-foreground">
                  {t("writing.settings.profileDoor.note")}
                </p>
              </div>
              <button
                type="button"
                disabled={busy || dirty}
                onClick={() => {
                  onClose();
                  void navigate({ to: "/settings", hash: "profil-sektion" });
                }}
                className={`inline-flex h-9 shrink-0 items-center gap-1.5 rounded-[var(--radius-sm)] border border-border bg-surface-container-lowest px-3 text-label font-medium text-primary transition-colors hover:bg-surface-container ${FOCUS} ${busy || dirty ? "cursor-not-allowed opacity-50" : ""}`}
              >
                {t("writing.settings.profileDoor.action")}
                <Icon name="arrowRight" size={14} />
              </button>
            </div>
          </section>
        </div>

    </Dialog>
  );
}
