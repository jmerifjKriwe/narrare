/**
 * The timeline event form state, split out of timelineDialogs.tsx: the
 * pure form/value conversions the create and edit dialogs share.
 */

import type { TimelineEvent } from "@shell/lib/api/client";
import { type TimelineEventChanges } from "./planningQuery";


/** The event form's shared fields: the state a create seeds empty and an
 *  edit prefills from the row — plus the names editor's pending draft:
 *  never a field of the row (it crosses no wire), but the dirty guard
 *  must see it or Escape would discard it silently. */
export interface EventFormState {
  title: string;
  dateLabel: string;
  description: string;
  chapterId: string;
  positionInput: string;
  names: string[];
  namesDraft: string;
}


export function eventFormState(event: TimelineEvent | null): EventFormState {
  return {
    title: event?.title ?? "",
    dateLabel: event?.date_label ?? "",
    description: event?.description ?? "",
    chapterId: event?.chapter_id ?? "",
    positionInput: event?.position == null ? "" : String(event.position),
    names: event ? [...event.character_names] : [],
    namesDraft: "",
  };
}


/** The position input's honest answer: null for the empty box (unordered,
 *  listed last), the whole number the writer typed, or null when the text
 *  names none — the dialogs' guard shows its own words before the wire
 *  would answer a 422 for a fraction. */
export function parsePosition(input: string): number | null {
  const text = input.trim();
  if (text === "") return null;
  const value = Number(text);
  return Number.isInteger(value) ? value : null;
}


/** The names that cross the wire: the standing chips plus a pending
 *  draft — a save commits what the writer typed, exactly as Enter, a
 *  comma and a blur do; an empty trim or a doubled name adds nothing. */
export function committedNames(form: EventFormState): string[] {
  const name = form.namesDraft.trim();
  if (name === "" || form.names.includes(name)) return form.names;
  return [...form.names, name];
}


/** The dirtied fields of an edit, as the PUT's partial body: only what the
 *  writer changed crosses the wire, and a cleared chapter link or position
 *  rides as the carried null that clears it (the server's contract). */
export function eventChanges(event: TimelineEvent, form: EventFormState): TimelineEventChanges {
  const changes: TimelineEventChanges = {};
  if (form.title.trim() !== event.title) changes.title = form.title.trim();
  if (form.description !== event.description) changes.description = form.description;
  if (form.dateLabel !== event.date_label) changes.date_label = form.dateLabel;
  if (form.names.join("\u0000") !== event.character_names.join("\u0000")) {
    changes.character_names = form.names;
  }
  if (form.chapterId !== (event.chapter_id ?? "")) {
    changes.chapter_id = form.chapterId === "" ? null : form.chapterId;
  }
  const originalPosition = event.position == null ? "" : String(event.position);
  if (form.positionInput.trim() !== originalPosition) {
    changes.position = parsePosition(form.positionInput);
  }
  return changes;
}
