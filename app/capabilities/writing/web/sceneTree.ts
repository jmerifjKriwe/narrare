/**
 * Scene-tree derivations, split out of workspace.ts: the pure ordering
 * and labelling rules the explorer and rail read (scene entries, tension
 * codes, stage titles). No queries, no mutation.
 */

import { type Chapter, type Scene, type Storyboard } from "@shell/lib/api/client";
import { catalogs } from "@shell/lib/generated/catalogs";
import type { MessageKey } from "@shell/lib/i18n";


/** A scene's or chapter's title as the page speaks it: the trimmed title,
 *  or the localized placeholder — the database stores no locale (the
 *  backend's own rule for the empty default). */
export function sceneTitle(title: string, placeholder: string): string {
  return title.trim() !== "" ? title : placeholder;
}


/** One scene standing in its chapter — the tree's and the editor's row. */
export interface SceneEntry {
  scene: Scene;
  chapter: Chapter;
}


/**
 * The book's scenes in reading order: chapters in the list's own (position)
 * order, each chapter's scenes sorted by position. The answers may arrive
 * unsorted; the position column is the authority, never the arrival order.
 */
export function orderedSceneEntries(
  chapters: readonly Chapter[],
  scenesByChapter: ReadonlyMap<string, readonly Scene[]>,
): SceneEntry[] {
  const entries: SceneEntry[] = [];
  for (const chapter of chapters) {
    const scenes = [...(scenesByChapter.get(chapter.id) ?? [])].sort(
      (a, b) => a.position - b.position,
    );
    for (const scene of scenes) entries.push({ scene, chapter });
  }
  return entries;
}


/**
 * The last-edited scene — the hero door's resume target and the workspace's
 * default active marker, one rule in one home. Parsed instants (two ISO
 * strings with different offsets do not order as their moments do), with a
 * tie preferring the LATER entry in position order: the API carries
 * microseconds but JS Dates truncate to milliseconds, so equal instants
 * really mean "same millisecond". The entries are in position order, and
 * the later position is the later write of an import (rows are created in
 * reading order) and the more recent one in the book — so the tie-break is
 * deterministic AND meaningful.
 */
export function lastEditedEntry(entries: readonly SceneEntry[]): SceneEntry | null {
  let best: SceneEntry | null = null;
  for (const entry of entries) {
    if (best === null || Date.parse(entry.scene.updated_at) >= Date.parse(best.scene.updated_at)) {
      best = entry;
    }
  }
  return best;
}


/** The draft's K1-S2 badge numbers, counted from one. The backend's own
 *  numbering: chapters are 0-based, scenes 1-based (the migration wraps
 *  each chapter's prose at position 1, `positions.py`) — the scene's
 *  position IS its ordinal, the chapter's needs the +1. */
export function sceneCodeNumbers(entry: SceneEntry): { chapter: number; scene: number } {
  return { chapter: entry.chapter.position + 1, scene: entry.scene.position };
}


/** One code on the tension card's label row. */
export interface TensionCode {
  chapter: number;
  scene: number;
  active: boolean;
}


/**
 * The tension card's three labels — the first, the active and the last
 * scene — deduplicated when they coincide (a one-scene book stands once).
 * The codes are the rows' own; the curve above them is the drafted
 * placeholder (INTERIM #879 — no tension data exists).
 */
export function tensionCodes(
  entries: readonly SceneEntry[],
  active: SceneEntry | null,
): TensionCode[] {
  if (entries.length === 0) return [];
  const firstEntry = entries[0];
  const lastEntry = entries[entries.length - 1];
  if (firstEntry === undefined || lastEntry === undefined) return [];
  const picks = [firstEntry, active ?? firstEntry, lastEntry];
  const codes: TensionCode[] = [];
  for (const entry of picks) {
    const { chapter, scene } = sceneCodeNumbers(entry);
    const isActive = active !== null && entry.scene.id === active.scene.id;
    const existing = codes.find((code) => code.chapter === chapter && code.scene === scene);
    if (existing) existing.active = existing.active || isActive;
    else codes.push({ chapter, scene, active: isActive });
  }
  return codes;
}


/**
 * The staged chapter's stage title key, resolved against the merged catalog
 * (the writing catalogs carry the storyboard's stage words — planning owns
 * no web surface). A chapter no stage holds, a storyboard that never
 * answered, or a title key the catalog does not carry: the neutral `null`,
 * never a raw key and never a guessed stage.
 */
export function stageTitleKey(
  storyboard: Storyboard | null | undefined,
  chapterId: string | null,
): MessageKey | null {
  if (storyboard == null || chapterId === null) return null;
  for (const stage of storyboard.stages) {
    if ((stage.chapters ?? []).some((chapter) => chapter.chapter_id === chapterId)) {
      // The membership check is the cast's guard: only a key the source
      // catalog carries reaches the message function.
      return stage.title_key in catalogs.en ? (stage.title_key as MessageKey) : null;
    }
  }
  return null;
}
