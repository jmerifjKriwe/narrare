/**
 * The content pipeline in one door: parse → profile filter → canonical text
 * and plain projection. Every consumer that reads canonical text calls this,
 * never a string of its own.
 */
import type { Canonicalized, ProfileId } from "./ast";
import { normalizeDocument, type NormalizeOptions } from "./normalize";
import { parseDocument } from "./parse";
import { projectDocument } from "./project";
import { serializeDocument } from "./serialize";

export type { Block, Canonicalized, Document, Inline, Normalization, ProfileId } from "./ast";
export { projectDocument, projectInlinesPlain } from "./project";
export { normalizeDocument } from "./normalize";
export { parseDocument } from "./parse";
export { SCENE_PROFILE_ID } from "./profiles";
export { serializeDocument } from "./serialize";

export function canonicalize(
  text: string,
  profile: ProfileId,
  options: NormalizeOptions = {},
): Canonicalized {
  const raw = parseDocument(text);
  const { document, normalizations } = normalizeDocument(raw, profile, options);
  return {
    text: serializeDocument(document, profile),
    document,
    plain: projectDocument(document),
    normalizations,
  };
}

/** The plain-text projection of any text read as `profile`. */
export function projectText(text: string, profile: ProfileId, options: NormalizeOptions = {}): string {
  return canonicalize(text, profile, options).plain;
}
