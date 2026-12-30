// @vitest-environment jsdom
/**
 * The shared voice-draft hook (shell): baseline/fields seeding, the
 * diff-only save body, and the background-refresh merge both voice
 * forms ride. The form-level pins (the character card, the author
 * form) prove the same behaviours through the real surfaces; here the
 * mechanics are pinned once, at the seam both forms share.
 */
import { act, cleanup, render, renderHook } from "@testing-library/react";
import { createElement, useLayoutEffect } from "react";
import { afterEach, describe, expect, it } from "vitest";

import { listOf, normalizeStamp, useVoiceDraft, type VoiceDraftSource } from "./voiceDraft";

type Row = { diction: string | null; catchphrases: string[]; tense: string | null };
type F = { diction: string; catchphrases: string; tense: string };

const EMPTY: F = { diction: "", catchphrases: "", tense: "" };

function toFields(row: Row): F {
  return {
    diction: row.diction ?? "",
    catchphrases: row.catchphrases.join("\n"),
    tense: row.tense ?? "",
  };
}

const V1: Row = { diction: "Alt", catchphrases: ["a", "b"], tense: "Präsens" };
const V2: Row = { diction: "Server neu", catchphrases: ["c"], tense: "Präteritum" };

const TEXT_KEYS = ["diction", "tense"] as const;
const LIST_KEYS = ["catchphrases"] as const;

function setup(initial: VoiceDraftSource<Row>, seedKey = "scope-1") {
  let source = initial;
  let key = seedKey;
  const renders: Array<{ seeded: boolean; fields: F }> = [];
  const hook = renderHook(() => {
    const draft = useVoiceDraft<Row, F>({
      seedKey: key,
      source,
      empty: EMPTY,
      textKeys: TEXT_KEYS,
      listKeys: LIST_KEYS,
      toFields,
    });
    renders.push({ seeded: draft.seeded, fields: draft.fields });
    return draft;
  });
  return {
    renders,
    hook,
    update(next: VoiceDraftSource<Row>) {
      source = next;
      hook.rerender();
    },
    switchScope(nextKey: string, next: VoiceDraftSource<Row>) {
      key = nextKey;
      source = next;
      hook.rerender();
    },
  };
}

afterEach(() => {
  cleanup();
});

describe("listOf — the server's list normalisation, mirrored", () => {
  it("trims, drops blanks and duplicates keep-first", () => {
    expect(listOf(" a \n\n a\nb \n")).toEqual(["a", "b"]);
    expect(listOf("")).toEqual([]);
  });
});

// The beginScope probe: a mounted hook whose draft lands in a module-level
// slot (the harness component stands at module scope).
const probeSlot: { draft: ReturnType<typeof useVoiceDraft<Row, F>> | null } = { draft: null };
function Probe() {
  const draft = useVoiceDraft<Row, F>({
    seedKey: "scope-1",
    source: { status: "ok", row: V1, version: "v1" },
    empty: EMPTY,
    textKeys: TEXT_KEYS,
    listKeys: LIST_KEYS,
    toFields,
  });
  probeSlot.draft = draft;
  useLayoutEffect(() => draft.beginScope(), [draft.beginScope]);
  return null;
}

describe("useVoiceDraft — seeding", () => {
  it("seeds baseline and fields from the ok row, clean", () => {
    const { hook } = setup({ status: "ok", row: V1, version: "v1" });
    expect(hook.result.current.fields).toEqual(toFields(V1));
    expect(hook.result.current.baseline).toEqual(toFields(V1));
    expect(hook.result.current.dirty).toBe(false);
    expect(hook.result.current.changes).toEqual({});
  });

  it("seeds the honest blank on missing (404)", () => {
    const { hook } = setup({ status: "missing" });
    expect(hook.result.current.fields).toEqual(EMPTY);
    expect(hook.result.current.dirty).toBe(false);
  });

  it("keeps the blank while pending, then seeds when the row lands", () => {
    const { hook, update } = setup({ status: "pending" });
    expect(hook.result.current.fields).toEqual(EMPTY);
    update({ status: "ok", row: V1, version: "v1" });
    expect(hook.result.current.fields).toEqual(toFields(V1));
  });

  it("a scope switch replaces both, never merges across scopes", () => {
    const { hook, switchScope } = setup({ status: "ok", row: V1, version: "v1" });
    act(() => hook.result.current.setField("diction", "Entwurf"));
    expect(hook.result.current.dirty).toBe(true);
    switchScope("scope-2", { status: "ok", row: V2, version: "v1" });
    expect(hook.result.current.fields).toEqual(toFields(V2));
    expect(hook.result.current.dirty).toBe(false);
  });

  it("reports seeded only after the addressed scope's seed lands", () => {
    const { renders, hook } = setup({ status: "ok", row: V1, version: "v1" });
    expect(renders[0]).toMatchObject({ seeded: false, fields: EMPTY });
    expect(renders.at(-1)).toMatchObject({ seeded: true, fields: toFields(V1) });
    expect(hook.result.current.seeded).toBe(true);
  });

  it("a scope key change reports unseeded until the new seed commits", () => {
    const { switchScope, update, hook } = setup({ status: "ok", row: V1, version: "v1" });
    switchScope("scope-2", { status: "pending" });
    expect(hook.result.current.seeded).toBe(false);
    update({ status: "ok", row: V2, version: "v1" });
    expect(hook.result.current.seeded).toBe(true);
    expect(hook.result.current.fields).toEqual(toFields(V2));
  });

  it("beginScope blanks and clears seeded; the next row restores it", () => {
    const { hook, update } = setup({ status: "ok", row: V1, version: "v1" });
    act(() => hook.result.current.beginScope());
    expect(hook.result.current.fields).toEqual(EMPTY);
    expect(hook.result.current.seeded).toBe(false);
    update({ status: "ok", row: V2, version: "v2" });
    expect(hook.result.current.seeded).toBe(true);
  });

  it("reseed marks the current scope seeded before the source catches up", () => {
    const { hook, update } = setup({ status: "ok", row: V1, version: "v1" });
    act(() => hook.result.current.reseed(toFields(V2), "v2"));
    expect(hook.result.current.seeded).toBe(true);
    update({ status: "pending" });
    expect(hook.result.current.seeded).toBe(true);
    update({ status: "ok", row: V2, version: "v2" });
    expect(hook.result.current.seeded).toBe(true);
  });

  it("a missing row counts as seeded and a failed row does not", () => {
    const missing = setup({ status: "missing" });
    expect(missing.hook.result.current.seeded).toBe(true);
    cleanup();
    const failed = setup({ status: "failed" });
    expect(failed.hook.result.current.seeded).toBe(false);
  });

  it("beginScope in a layout effect stops the same commit's pending seed", () => {
    render(createElement(Probe));
    expect(probeSlot.draft?.fields).toEqual(EMPTY);
    expect(probeSlot.draft?.seeded).toBe(false);
  });
});

describe("useVoiceDraft — the diff-only save body", () => {
  it("carries only the changed fields: trimmed text, null clear, normalised lists", () => {
    const { hook } = setup({ status: "ok", row: V1, version: "v1" });
    act(() => hook.result.current.setField("diction", "  Neu  "));
    expect(hook.result.current.changes).toEqual({ diction: "Neu" });
    // A reformat-only list edit normalises to the baseline: no change rides.
    act(() => hook.result.current.setField("catchphrases", " a \n\na\nb "));
    expect(hook.result.current.changes).toEqual({ diction: "Neu" });
    act(() => hook.result.current.setField("catchphrases", "a\nc"));
    expect(hook.result.current.changes).toEqual({ diction: "Neu", catchphrases: ["a", "c"] });
    // Blanking a stored text field is the explicit clear.
    act(() => hook.result.current.setField("tense", "   "));
    expect(hook.result.current.changes).toEqual({
      diction: "Neu",
      catchphrases: ["a", "c"],
      tense: null,
    });
  });

  it("a value reverted to the stored one is no change", () => {
    const { hook } = setup({ status: "ok", row: V1, version: "v1" });
    act(() => hook.result.current.setField("diction", "Entwurf"));
    expect(hook.result.current.dirty).toBe(true);
    act(() => hook.result.current.setField("diction", "Alt"));
    expect(hook.result.current.dirty).toBe(false);
  });
});

describe("useVoiceDraft — background refresh", () => {
  it("a dirty draft survives a newer row: dirty fields keep, untouched follow, baseline advances", () => {
    const { hook, update } = setup({ status: "ok", row: V1, version: "v1" });
    expect(hook.result.current.seeded).toBe(true);
    act(() => hook.result.current.setField("diction", "Entwurf"));
    update({ status: "ok", row: V2, version: "v2" });
    expect(hook.result.current.seeded).toBe(true);
    expect(hook.result.current.fields.diction).toBe("Entwurf");
    expect(hook.result.current.fields.tense).toBe("Präteritum");
    expect(hook.result.current.fields.catchphrases).toBe("c");
    expect(hook.result.current.baseline).toEqual(toFields(V2));
    expect(hook.result.current.dirty).toBe(true);
    expect(hook.result.current.changes).toEqual({ diction: "Entwurf" });
  });

  it("a clean form re-seeds from the newer row", () => {
    const { hook, update } = setup({ status: "ok", row: V1, version: "v1" });
    update({ status: "ok", row: V2, version: "v2" });
    expect(hook.result.current.fields).toEqual(toFields(V2));
    expect(hook.result.current.baseline).toEqual(toFields(V2));
    expect(hook.result.current.dirty).toBe(false);
  });

  it("a failed read keeps the standing answers and the draft", () => {
    const { hook, update } = setup({ status: "ok", row: V1, version: "v1" });
    act(() => hook.result.current.setField("diction", "Entwurf"));
    update({ status: "failed" });
    expect(hook.result.current.fields.diction).toBe("Entwurf");
    expect(hook.result.current.baseline).toEqual(toFields(V1));
  });

  it("reseed (the saved row) replaces and remembers its version", () => {
    const { hook, update } = setup({ status: "ok", row: V1, version: "v1" });
    act(() => hook.result.current.setField("diction", "Entwurf"));
    act(() => hook.result.current.reseed(toFields(V2), "v2"));
    expect(hook.result.current.fields).toEqual(toFields(V2));
    expect(hook.result.current.dirty).toBe(false);
    // The invalidation's re-read of the same version does not seed again.
    update({ status: "ok", row: { ...V2, diction: "Nachzügler" }, version: "v2" });
    expect(hook.result.current.fields.diction).toBe("Server neu");
  });

  it("beginScope blanks at once and the next settled row replaces", () => {
    const { hook, update } = setup({ status: "ok", row: V1, version: "v1" });
    act(() => hook.result.current.setField("diction", "Entwurf"));
    act(() => hook.result.current.beginScope());
    expect(hook.result.current.fields).toEqual(EMPTY);
    expect(hook.result.current.baseline).toEqual(EMPTY);
    update({ status: "ok", row: V2, version: "v2" });
    expect(hook.result.current.fields).toEqual(toFields(V2));
  });

  it("resetFields restores the baseline (discard)", () => {
    const { hook } = setup({ status: "ok", row: V1, version: "v1" });
    act(() => hook.result.current.setField("diction", "Entwurf"));
    act(() => hook.result.current.resetFields());
    expect(hook.result.current.fields).toEqual(toFields(V1));
    expect(hook.result.current.dirty).toBe(false);
  });

  it("a stale ok echo after reseed is ignored: the saved answers stand", () => {
    const { hook, update } = setup({
      status: "ok",
      row: V1,
      version: "row-1|2026-01-01T00:00:00Z",
    });
    act(() => hook.result.current.setField("diction", "Entwurf"));
    act(() => hook.result.current.reseed(toFields(V2), "row-1|2026-01-02T00:00:00Z"));
    // While the post-save refetch is pending the query still holds the
    // pre-save row: same row id, older stamp — a stale echo.
    update({ status: "ok", row: V1, version: "row-1|2026-01-01T00:00:00Z" });
    expect(hook.result.current.fields).toEqual(toFields(V2));
    expect(hook.result.current.baseline).toEqual(toFields(V2));
    expect(hook.result.current.dirty).toBe(false);
    // A different row id at an older stamp is stale too: ignored.
    update({ status: "ok", row: V1, version: "row-2|2026-01-01T00:00:00Z" });
    expect(hook.result.current.fields).toEqual(toFields(V2));
    expect(hook.result.current.baseline).toEqual(toFields(V2));
    // A different row id with a newer stamp seeds through the existing
    // paths (clean form: replace).
    update({ status: "ok", row: V1, version: "row-2|2026-01-03T00:00:00Z" });
    expect(hook.result.current.fields).toEqual(toFields(V1));
    expect(hook.result.current.baseline).toEqual(toFields(V1));
  });

  it("the default-row echo behind a just-created override is ignored after reseed", () => {
    // Opened on the resolved default row (row-1); the save created a
    // per-book override row (row-2, newer stamp). While the refetch is
    // pending the query still holds the default row — a different id
    // at an older stamp, and exactly the pre-save read entry.
    const { hook, update } = setup({
      status: "ok",
      row: V1,
      version: "row-1|2026-01-01T00:00:00Z",
    });
    act(() => hook.result.current.setField("diction", "Entwurf"));
    act(() => hook.result.current.reseed(toFields(V2), "row-2|2026-01-02T00:00:00Z"));
    update({ status: "ok", row: V1, version: "row-1|2026-01-01T00:00:00Z" });
    expect(hook.result.current.fields).toEqual(toFields(V2));
    expect(hook.result.current.baseline).toEqual(toFields(V2));
    expect(hook.result.current.dirty).toBe(false);
    // A newer-stamp row still merges per dirty state (dirty here).
    expect(hook.result.current.seeded).toBe(true);
    act(() => hook.result.current.setField("diction", "Zweitentwurf"));
    update({ status: "ok", row: V1, version: "row-2|2026-01-03T00:00:00Z" });
    expect(hook.result.current.seeded).toBe(true);
    expect(hook.result.current.fields.diction).toBe("Zweitentwurf");
    expect(hook.result.current.fields.tense).toBe("Präsens");
    expect(hook.result.current.baseline).toEqual(toFields(V1));
  });

  it("a missing echo after reseed is ignored: the saved answers stand", () => {
    // The retained 404: the form opened on missing, the save created the
    // row and reseeded from it, the query still answers 404.
    const { hook, update } = setup({ status: "missing" });
    act(() => hook.result.current.setField("diction", "Entwurf"));
    act(() => hook.result.current.reseed(toFields(V2), "row-1|2026-01-02T00:00:00Z"));
    update({ status: "missing" });
    expect(hook.result.current.fields).toEqual(toFields(V2));
    expect(hook.result.current.baseline).toEqual(toFields(V2));
    expect(hook.result.current.dirty).toBe(false);
  });

  it("a genuine later missing after a save seeds empty honestly, then a newer row still seeds", () => {
    const { hook, update } = setup({
      status: "ok",
      row: V1,
      version: "row-1|2026-01-01T00:00:00Z",
    });
    act(() => hook.result.current.setField("diction", "Entwurf"));
    act(() => hook.result.current.reseed(toFields(V2), "row-1|2026-01-02T00:00:00Z"));
    // Not the retained echo (the pre-save read was the ok row): a 404
    // now is the row gone — the honest blank seeds.
    update({ status: "missing" });
    expect(hook.result.current.fields).toEqual(EMPTY);
    expect(hook.result.current.baseline).toEqual(EMPTY);
    expect(hook.result.current.dirty).toBe(false);
    // The refetch lands with a newer stamp of the same row: seeded.
    update({ status: "ok", row: V1, version: "row-1|2026-01-03T00:00:00Z" });
    expect(hook.result.current.fields).toEqual(toFields(V1));
    expect(hook.result.current.baseline).toEqual(toFields(V1));
    expect(hook.result.current.dirty).toBe(false);
  });

  it("create-then-delete: the confirming read clears the retained-404 echo, so a later genuine missing seeds empty", () => {
    // Opened on 404 (no row yet): the retained pre-save 404 is the echo.
    const { hook, update } = setup({ status: "missing" });
    act(() => hook.result.current.setField("diction", "Entwurf"));
    act(() => hook.result.current.reseed(toFields(V2), "row-1|2026-01-02T00:00:00Z"));
    // While the post-save refetch is pending the query still answers
    // 404: the retained echo is held and the saved answers stand.
    update({ status: "missing" });
    expect(hook.result.current.fields).toEqual(toFields(V2));
    expect(hook.result.current.baseline).toEqual(toFields(V2));
    // The confirming refetch lands with the saved version: the echo is
    // spent (the seededFor early-return must clear it).
    update({ status: "ok", row: V2, version: "row-1|2026-01-02T00:00:00Z" });
    expect(hook.result.current.fields).toEqual(toFields(V2));
    expect(hook.result.current.baseline).toEqual(toFields(V2));
    // A later genuine 404 (deleted/retyped elsewhere) is a different
    // event, not the stale echo: the honest blank seeds.
    update({ status: "missing" });
    expect(hook.result.current.fields).toEqual(EMPTY);
    expect(hook.result.current.baseline).toEqual(EMPTY);
    expect(hook.result.current.dirty).toBe(false);
  });

  it("a same-row fractional stamp newer within the same second is accepted, not read as stale", () => {
    const { hook, update } = setup({
      status: "ok",
      row: V1,
      version: "row-1|2026-01-01T12:00:00Z",
    });
    update({
      status: "ok",
      row: V2,
      version: "row-1|2026-01-01T12:00:00.100000Z",
    });
    expect(hook.result.current.fields).toEqual(toFields(V2));
    expect(hook.result.current.baseline).toEqual(toFields(V2));
    expect(hook.result.current.dirty).toBe(false);
  });

  it("a same-row whole-second stamp older than a seeded fractional stamp is ignored", () => {
    const { hook, update } = setup({
      status: "ok",
      row: V1,
      version: "row-1|2026-01-01T12:00:00.100000Z",
    });
    update({
      status: "ok",
      row: V2,
      version: "row-1|2026-01-01T12:00:00Z",
    });
    expect(hook.result.current.fields).toEqual(toFields(V1));
    expect(hook.result.current.baseline).toEqual(toFields(V1));
  });

  it("a different-row fractional stamp newer within the same second is accepted", () => {
    const { hook, update } = setup({
      status: "ok",
      row: V1,
      version: "row-1|2026-01-01T12:00:00Z",
    });
    update({
      status: "ok",
      row: V2,
      version: "row-2|2026-01-01T12:00:00.100000Z",
    });
    expect(hook.result.current.fields).toEqual(toFields(V2));
    expect(hook.result.current.baseline).toEqual(toFields(V2));
  });

  it("a different-row whole-second stamp older than a seeded fractional stamp is ignored", () => {
    const { hook, update } = setup({
      status: "ok",
      row: V1,
      version: "row-1|2026-01-01T12:00:00.100000Z",
    });
    update({
      status: "ok",
      row: V2,
      version: "row-2|2026-01-01T12:00:00Z",
    });
    expect(hook.result.current.fields).toEqual(toFields(V1));
    expect(hook.result.current.baseline).toEqual(toFields(V1));
  });

  it("a newer stamp of the same row still merges when dirty, then replaces when clean", () => {
    const { hook, update } = setup({
      status: "ok",
      row: V1,
      version: "row-1|2026-01-01T00:00:00Z",
    });
    expect(hook.result.current.seeded).toBe(true);
    act(() => hook.result.current.setField("diction", "Entwurf"));
    update({ status: "ok", row: V2, version: "row-1|2026-01-02T00:00:00Z" });
    expect(hook.result.current.seeded).toBe(true);
    expect(hook.result.current.fields.diction).toBe("Entwurf");
    expect(hook.result.current.fields.tense).toBe("Präteritum");
    expect(hook.result.current.baseline).toEqual(toFields(V2));
    act(() => hook.result.current.resetFields());
    update({ status: "ok", row: V1, version: "row-1|2026-01-03T00:00:00Z" });
    expect(hook.result.current.fields).toEqual(toFields(V1));
    expect(hook.result.current.baseline).toEqual(toFields(V1));
    expect(hook.result.current.dirty).toBe(false);
  });
});

describe("normalizeStamp", () => {
  it("pads a whole-second stamp to microseconds and keeps the zone", () => {
    expect(normalizeStamp("2026-01-01T12:00:00Z")).toBe("2026-01-01T12:00:00.000000Z");
    expect(normalizeStamp("2026-01-01T12:00:00+02:00")).toBe(
      "2026-01-01T12:00:00.000000+02:00",
    );
  });

  it("pads a short fraction and truncates beyond six digits", () => {
    expect(normalizeStamp("2026-01-01T12:00:00.1Z")).toBe("2026-01-01T12:00:00.100000Z");
    expect(normalizeStamp("2026-01-01T12:00:00.1+02:00")).toBe(
      "2026-01-01T12:00:00.100000+02:00",
    );
    expect(normalizeStamp("2026-01-01T12:00:00.123456789Z")).toBe(
      "2026-01-01T12:00:00.123456Z",
    );
  });

  it("passes the empty and non-ISO stamps through unchanged", () => {
    expect(normalizeStamp("")).toBe("");
    expect(normalizeStamp("not-a-stamp")).toBe("not-a-stamp");
  });
});
