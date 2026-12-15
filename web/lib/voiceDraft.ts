/**
 * The voice-profile draft plumbing (contract 2.3): one baseline/fields
 * pair per form, shared by the character card (knowledge) and the author
 * form (settings) so both speak the same save contract. The surfaces,
 * labels and footers stay per-capability; only the draft mechanics live
 * here (the shell's one hook for the two voice forms).
 *
 * Baseline vs fields: `baseline` is the server row as last seeded (the
 * stored answers); `fields` is what the writer sees. The save carries
 * ONLY the fields whose normalised answer differs from the baseline
 * (diff-only PATCH): an unchanged field is absent and the server keeps
 * the stored value, so a whole-form save can never clobber a concurrent
 * edit made in another tab. Text compares trimmed (a blanked text field
 * carries its explicit null); lists compare their normalised joins.
 *
 * Seeding: a scope/entity switch or the first settled read seeds both
 * from the server row (a 404 seeds the honest blank — empty means
 * empty). A BACKGROUND refresh (same scope, newer row version) while
 * the form is dirty MERGES: the baseline becomes the new server row;
 * fields keep their locally-dirty values (dirty against the OLD
 * baseline) and take the new server values for untouched fields — a
 * refetch never eats a draft. A clean form simply re-seeds both. An
 * explicit save re-seeds from the mutation response (`reseed`) and
 * discard restores the baseline (`resetFields`); both always replace.
 */

import { useCallback, useEffect, useRef, useState } from "react";

/**
 * One entry per line, normalised server-side on save (trim, drop blanks,
 * dedupe keep-first) — mirrored here so the dirty comparison and the
 * carried body already speak the server's shape.
 */
export function listOf(value: string): string[] {
  const seen = new Set<string>();
  const entries: string[] = [];
  for (const line of value.split("\n")) {
    const entry = line.trim();
    if (entry === "" || seen.has(entry)) continue;
    seen.add(entry);
    entries.push(entry);
  }
  return entries;
}

/** The read's settled state as the draft sees it: pending and a failed
 *  read keep the standing answers; missing (404) seeds the honest blank;
 *  ok carries the row and its version (a new version is a background
 *  refresh). */
export type VoiceDraftSource<Row> =
  | { status: "pending" }
  | { status: "missing" }
  | { status: "failed" }
  | { status: "ok"; row: Row; version: string };

export type VoiceDraftConfig<Row, F extends Record<string, string>> = {
  /** The addressed scope/entity identity: a change re-seeds (a switch). */
  seedKey: string;
  source: VoiceDraftSource<Row>;
  /** The blank form (404 / pre-seed). */
  empty: F;
  /** Text keys: compared trimmed; a changed blank carries null. */
  textKeys: readonly (keyof F)[];
  /** List keys: one entry per line; compared normalised. */
  listKeys: readonly (keyof F)[];
  /** The server row as form fields (the per-surface mapper). */
  toFields: (row: Row) => F;
};

/** The diff-only PATCH body: only the changed fields, each in the wire
 *  shape (trimmed text or its null clear, normalised list arrays). */
export type VoiceDraftChanges<F extends Record<string, string>> = Partial<
  Record<keyof F, string | string[] | null>
>;

/** Whether one field's normalised answer differs between fields and
 *  baseline — the dirty test the merge and the diff both read. */
function keyDirty<F extends Record<string, string>>(
  listKeys: readonly (keyof F)[],
  fields: F,
  baseline: F,
  key: keyof F,
): boolean {
  if (listKeys.includes(key)) {
    return listOf(fields[key] ?? "").join("\n") !== listOf(baseline[key] ?? "").join("\n");
  }
  return (fields[key] ?? "").trim() !== (baseline[key] ?? "").trim();
}

/** The diff-only PATCH body: only the fields whose normalised answer
 *  differs from the stored baseline ride; a blanked text field carries
 *  its null. */
export function voiceChangesFor<F extends Record<string, string>>(
  textKeys: readonly (keyof F)[],
  listKeys: readonly (keyof F)[],
  fields: F,
  baseline: F,
): VoiceDraftChanges<F> {
  const changes: VoiceDraftChanges<F> = {};
  for (const key of textKeys) {
    const value = (fields[key] ?? "").trim();
    if (value !== (baseline[key] ?? "").trim()) changes[key] = value === "" ? null : value;
  }
  for (const key of listKeys) {
    const value = listOf(fields[key] ?? "");
    if (value.join("\n") !== listOf(baseline[key] ?? "").join("\n")) changes[key] = value;
  }
  return changes;
}

/**
 * The draft state both voice forms mount: baseline/fields seeded from
 * the addressed scope's server row, diff-only changes, dirty-merge on
 * background refresh (see the module note). The caller owns the query,
 * the save mutation and every surface word; this hook owns only the
 * answers' lifecycle.
 */
export function useVoiceDraft<Row, F extends Record<string, string>>(
  config: VoiceDraftConfig<Row, F>,
) {
  const { seedKey, source, empty, textKeys, listKeys, toFields } = config;
  const [fields, setFields] = useState<F>(empty);
  const [baseline, setBaseline] = useState<F>(empty);
  // The standing answers as the seeding effect last saw them: the merge
  // reads these (never a stale closure) when a background row lands.
  const fieldsRef = useRef(fields);
  const baselineRef = useRef(baseline);
  const seedKeyRef = useRef<string | null>(null);
  const seededFor = useRef<string | null>(null);

  useEffect(() => {
    fieldsRef.current = fields;
  }, [fields]);
  useEffect(() => {
    baselineRef.current = baseline;
  }, [baseline]);
  // The server's row seeds the form: once per scope and row version. A
  // scope switch replaces, a clean form re-seeds, a dirty form merges
  // (baseline becomes the new row; locally-dirty fields keep their
  // answers, untouched fields take the new server values). A pending or
  // failed read keeps the last standing answers.
  useEffect(() => {
    if (source.status === "pending" || source.status === "failed") return;
    const version = source.status === "ok" ? source.version : "none";
    const key = `${seedKey}|${version}`;
    if (seededFor.current === key) return;
    const serverFields = source.status === "ok" ? toFields(source.row) : empty;
    const scopeSwitch = seededFor.current === null || seedKeyRef.current !== seedKey;
    seededFor.current = key;
    seedKeyRef.current = seedKey;
    if (scopeSwitch) {
      setBaseline(serverFields);
      setFields(serverFields);
      return;
    }
    const currentFields = fieldsRef.current;
    const currentBaseline = baselineRef.current;
    const merged: F = { ...serverFields };
    let dirtyAny = false;
    for (const key of [...textKeys, ...listKeys]) {
      if (keyDirty(listKeys, currentFields, currentBaseline, key)) {
        const standing = currentFields[key];
        if (standing !== undefined) merged[key] = standing;
        dirtyAny = true;
      }
    }
    setBaseline(serverFields);
    setFields(dirtyAny ? merged : serverFields);
  }, [source, seedKey, empty, textKeys, listKeys, toFields]);

  const setField = useCallback((key: keyof F, value: string) => {
    setFields((current) => ({ ...current, [key]: value }));
  }, []);

  /** The saved truth stands in the fields at once, from the server's own
   *  row (the mutation response): baseline and fields both re-seed, and
   *  the version is remembered so the invalidation's re-read of the same
   *  row does not seed twice. */
  const reseed = useCallback(
    (next: F, version: string) => {
      seededFor.current = `${seedKeyRef.current ?? seedKey}|${version}`;
      seedKeyRef.current = seedKeyRef.current ?? seedKey;
      setBaseline(next);
      setFields(next);
    },
    [seedKey],
  );

  /** Verwerfen: back to the stored baseline's answers. */
  const resetFields = useCallback(() => {
    setFields(baselineRef.current);
  }, []);

  /** The scope switch's blank: the previous scope's answers retire at
   *  once; the new scope's resolved row seeds when its read lands. */
  const beginScope = useCallback(() => {
    seededFor.current = null;
    seedKeyRef.current = null;
    setFields(empty);
    setBaseline(empty);
  }, [empty]);

  const changes = voiceChangesFor(textKeys, listKeys, fields, baseline);
  const dirty = Object.keys(changes).length > 0;

  return { fields, baseline, setField, changes, dirty, reseed, resetFields, beginScope };
}
