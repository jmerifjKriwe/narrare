/**
 * The two content profiles, declared once.
 *
 * `scene-prose/1` carries paragraphs, hard breaks, emphasis, strong emphasis
 * and thematic breaks. `entity-dossier/1` carries the safe CommonMark subset
 * the dossier renders. Change 2 extends `scene-prose` with lists; until then
 * scene list markers degrade to paragraphs with a report.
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

export const SCENE_PROFILE: Profile = {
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
  "scene-prose/1": SCENE_PROFILE,
  "entity-dossier/1": ENTITY_PROFILE,
};

/** Only these schemes may become links in the dossier. */
export function safeLinkUrl(url: string): boolean {
  return /^(?:https?:|mailto:)/i.test(url.trim());
}
