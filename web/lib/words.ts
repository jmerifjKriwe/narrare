/**
 * The client half of the one word rule (R31). The server is the authority:
 * `repository.py` counts with a single whitespace class — the database's
 * `\s`, plus the three near spaces a browser counts (U+00A0, U+2007, U+202F)
 * — and trims and splits with that one class so the two ends cannot drift.
 *
 * The body is canonical `scene-prose/2` text: the count reads the plain-text
 * projection, so emphasis markers, list markers and a thematic-break line are
 * never words. The server's SQL expression applies the same strip before its
 * one whitespace rule; the two move together.
 */

import { projectText, SCENE_PROFILE_ID } from "./content";
import { formatNumber } from "./format";

/**
 * The shared class: trim the ends with it, split the middle with it, judge
 * emptiness by the trimmed value — never three sets, one.
 */
const WORD_GAP = /[\t\n\v\f\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+/;
// nosemgrep
const WORD_EDGE = new RegExp(`^${WORD_GAP.source}|${WORD_GAP.source}$`, "g");

/**
 * Count the words of a body — the same string the server counts. The body is
 * canonical scene text, so the projection strips inline marks and block
 * markers first; plain prose projects to itself. A body that is empty or
 * whitespace-only by the class is worth zero, which a bare split would count
 * as its one empty token.
 */
export function countWords(body: string): number {
  const trimmed = projectText(body, SCENE_PROFILE_ID).replace(WORD_EDGE, "");
  return trimmed === "" ? 0 : trimmed.split(WORD_GAP).length;
}

/**
 * The count as the locale groups it — the same figure a word-count message
 * prints through the ICU `#` in the active formatting locale — alone, for
 * the places that show the figure without the word.
 */
export function formatWordCount(count: number): string {
  return formatNumber(count);
}
