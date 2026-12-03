/**
 * The content profiles, declared once.
 *
 * `scene-prose/2` carries paragraphs, hard breaks, emphasis, strong emphasis,
 * thematic breaks and lists. `scene-prose/1` is the earlier pinned declaration
 * kept for the corpus and for pinned degradation tests: it carries the same
 * constructs without lists, so scene list markers degrade to paragraphs with a
 * report. `entity-dossier/1` carries the safe CommonMark subset the dossier
 * renders.
 */
import type { ProfileId } from "./ast";

export type Profile = {
  readonly id: ProfileId;
  readonly surface: "scene" | "entity";
  readonly headings: boolean;
  readonly lists: boolean;
  readonly blockquotes: boolean;
  readonly links: boolean;
  readonly thematicBreaks: boolean;
  readonly emphasis: boolean;
  readonly strong: boolean;
};

export const SCENE_PROFILE_V1: Profile = {
  id: "scene-prose/1",
  surface: "scene",
  headings: false,
  lists: false,
  blockquotes: false,
  links: false,
  thematicBreaks: true,
  emphasis: true,
  strong: true,
};

export const SCENE_PROFILE: Profile = {
  id: "scene-prose/2",
  surface: "scene",
  headings: false,
  lists: true,
  blockquotes: false,
  links: false,
  thematicBreaks: true,
  emphasis: true,
  strong: true,
};

/** The profile every scene consumer reads and writes. */
export const SCENE_PROFILE_ID: ProfileId = SCENE_PROFILE.id;

export const ENTITY_PROFILE: Profile = {
  id: "entity-dossier/1",
  surface: "entity",
  headings: true,
  lists: true,
  blockquotes: true,
  links: true,
  thematicBreaks: true,
  emphasis: true,
  strong: true,
};

export const PROFILES: Readonly<Record<ProfileId, Profile>> = {
  "scene-prose/1": SCENE_PROFILE_V1,
  "scene-prose/2": SCENE_PROFILE,
  "entity-dossier/1": ENTITY_PROFILE,
};

/** Only these schemes may become links in the dossier. */
export function safeLinkUrl(url: string): boolean {
  return /^(?:https?:|mailto:)/i.test(url.trim());
}
