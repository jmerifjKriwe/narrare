import { formatNumber } from "@shell/lib/format";

import { GENRE_PILLS, joinGenres, TARGET_WORDS_MAX } from "./newBook";

/**
 * The book-settings dialog's pure model (W4 Task 19) — the parsing and
 * joining the form rides, beside the new-book dialog's own model
 * (newBook.ts): the word-goal fields accept the locale's thousands
 * separators and answer to the column's shared bounds, the genre pills
 * round-trip the one joined string without losing a free-text part, and
 * the series select resolves the book's link against the user's list.
 *
 * Pure: no React, no state, no server writes. The dialog holds its
 * answers in component state — the dirty rule compares them against the
 * stored baseline, and Speichern carries the diff alone.
 */

/** A word-goal field's answer: a number within the column's bounds, the
 *  honest unset (null — the empty input), or the refusal ("invalid"). */
export type WordGoalAnswer = number | null | "invalid";

/** Parse a word-goal input: empty is the honest unset; the locale's
 *  thousands separators (de „65.000", en „65,000", fr „65 000") are
 *  stripped before the digits answer; anything else — or a value outside
 *  1…2³¹−1, the kernel contract's shared bounds — is the refusal. */
export function parseWordGoal(raw: string): WordGoalAnswer {
  const trimmed = raw.trim();
  if (trimmed === "") return null;
  const digits = trimmed.replace(/[.,\u00a0\u202f ]/g, "");
  if (!/^\d+$/.test(digits)) return "invalid";
  const value = Number(digits);
  if (!Number.isSafeInteger(value) || value < 1 || value > TARGET_WORDS_MAX) return "invalid";
  return value;
}

/** A stored goal as the input opens on it: the locale's grouped figure
 *  (the draft's „65.000" face), the unset as the empty field. */
export function formatGoalInput(value: number | null): string {
  return value === null ? "" : formatNumber(value);
}

/** The genre string as the pills open on it: the known vocabulary's
 *  values in the string's own order, and the remainder — a free-text part
 *  no pill names — kept verbatim so a save never silently drops it. */
export function genresFromNovel(genre: string | null): { pills: string[]; rest: string } {
  const parts = (genre ?? "")
    .split(", ")
    .map((part) => part.trim())
    .filter((part) => part !== "");
  const pills = parts.filter((part) => GENRE_PILLS.includes(part));
  const rest = parts.filter((part) => !GENRE_PILLS.includes(part)).join(", ");
  return { pills, rest };
}

/** The one string the PATCH carries: the selected pills joined the
 *  canonical way, the remainder appended — none of either is the honest
 *  null (the cleared genre). */
export function joinGenresWithRest(pills: readonly string[], rest: string): string | null {
  const known = joinGenres(pills);
  const trimmedRest = rest.trim();
  const joined = [known, trimmedRest].filter((part) => part !== "").join(", ");
  return joined === "" ? null : joined;
}

/** The book's series link as the select's value: the list row whose title
 *  the novel carries (NovelRead joins the title, not the id). A link whose
 *  series is gone — or no link at all — is the standalone option (null). */
export function seriesIdForTitle(
  series: readonly { id: string; title: string }[],
  seriesTitle: string | null,
): string | null {
  if (seriesTitle === null) return null;
  return series.find((row) => row.title === seriesTitle)?.id ?? null;
}

/** A volume input's answer: empty is the honest unset, a whole number
 *  from one up to the Integer column's ceiling (WORD_GOAL_MAX, the
 *  target's bound — the service refuses the same range) the volume,
 *  anything else the refusal. The series link's presence is the form's
 *  own cross-field rule (the server checks it too). */
export function parseVolume(raw: string): WordGoalAnswer {
  const trimmed = raw.trim();
  if (trimmed === "") return null;
  if (!/^\d+$/.test(trimmed)) return "invalid";
  const value = Number(trimmed);
  if (!Number.isSafeInteger(value) || value < 1 || value > TARGET_WORDS_MAX) return "invalid";
  return value;
}

/** The novel-sourced answers the dialog seeds from and the frozen baseline
 *  its dirty rule measures against (#1360): a refetch that lands while the
 *  dialog stands must not turn an untouched form dirty — the live prop was
 *  the comparison side while the form state stayed at its mount values.
 *  The wizard columns arrive optional on the client's type; the snapshot
 *  normalizes them (and the honest nulls) once. */
export type NovelBaseline = {
  title: string;
  author: string | null;
  genre: string | null;
  language: string | null;
  blurb: string | null;
  status: string | null;
  target_words: number | null;
  author_typology: string | null;
  dramatic_form: string | null;
  ai_role: string | null;
  canon_strictness: number | null;
  series_volume: number | null;
};

/** What a baseline is read from — the novel row's shape (NovelRead), the
 *  optional columns included. */
export type NovelBaselineSource = {
  title: string;
  author: string | null;
  genre: string | null;
  language: string | null;
  blurb: string | null;
  status?: string | null;
  target_words?: number | null;
  author_typology?: string | null;
  dramatic_form?: string | null;
  ai_role?: string | null;
  canon_strictness?: number | null;
  series_volume?: number | null;
};

/** The stored answers as one snapshot — the form's mount seed and the
 *  baseline an arriving read is compared against. */
export function novelBaseline(row: NovelBaselineSource): NovelBaseline {
  return {
    title: row.title,
    author: row.author ?? null,
    genre: row.genre ?? null,
    language: row.language ?? null,
    blurb: row.blurb ?? null,
    status: row.status ?? null,
    target_words: row.target_words ?? null,
    author_typology: row.author_typology ?? null,
    dramatic_form: row.dramatic_form ?? null,
    ai_role: row.ai_role ?? null,
    canon_strictness: row.canon_strictness ?? null,
    series_volume: row.series_volume ?? null,
  };
}

/** The genre string the form's pills and free-text remainder rejoin to —
 *  the baseline's comparison face, so a snapshot always reads clean. */
export function genreFromBaseline(baseline: NovelBaseline): string | null {
  const split = genresFromNovel(baseline.genre);
  return joinGenresWithRest(split.pills, split.rest);
}

/** Whether two snapshots carry the same stored answers — the adoption's
 *  guard, so a refetch with identical data never re-seeds the draft. */
export function sameNovelBaseline(a: NovelBaseline, b: NovelBaseline): boolean {
  return (
    a.title === b.title &&
    a.author === b.author &&
    a.genre === b.genre &&
    a.language === b.language &&
    a.blurb === b.blurb &&
    a.status === b.status &&
    a.target_words === b.target_words &&
    a.author_typology === b.author_typology &&
    a.dramatic_form === b.dramatic_form &&
    a.ai_role === b.ai_role &&
    a.canon_strictness === b.canon_strictness &&
    a.series_volume === b.series_volume
  );
}
