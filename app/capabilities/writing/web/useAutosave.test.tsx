// @vitest-environment jsdom
/**
 * The scene autosave (W4 Task 12) — the WP0b semantics the backend contract
 * expects, re-owned for prose scenes: an 800 ms debounce, a flush that
 * settles the latest draft before a leave, serialized writes, a refused
 * body that stays in memory and retries, and a status that tells the truth
 * (only a landed write is „saved"). The four-state vocabulary feeds the one
 * shell store the chrome reads. Fake timers drive the debounce; the PUT is
 * scripted at the client boundary, never faked below it.
 */
import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import { queryClient } from "@shell/lib/query";
import { getSaveStatus, setSaveStatus } from "@shell/lib/saveStatus";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";

import { sceneCommentsKey, sceneDiffKeyPrefix, sceneVersionsKey } from "./structure";
import { AUTOSAVE_DELAY_MS, useAutosave } from "./useAutosave";

const api = apiMock();
const SCENE = "s1";
const CHAPTER = "c1";
const NOVEL = "n1";
const SCENE_2 = "s2";
const CHAPTER_2 = "c2";
const NOVEL_2 = "n2";

/** The landed scene row as the PUT answers it; only the stamp varies. */
function sceneRow(
  bodyVersion = "v-next",
  overrides: { id?: string; chapterId?: string; body?: string; wordCount?: number } = {},
) {
  return {
    id: overrides.id ?? SCENE,
    chapter_id: overrides.chapterId ?? CHAPTER,
    title: "Szene",
    body: overrides.body ?? "Prosa",
    setting: null,
    story_time: null,
    position: 1,
    word_count: overrides.wordCount ?? 1,
    body_version: bodyVersion,
    created_at: "2026-11-01T10:00:00Z",
    updated_at: "2026-11-10T10:00:00Z",
  };
}

function ok(
  bodyVersion = "v-next",
  overrides: Parameters<typeof sceneRow>[1] = {},
) {
  return reply.put("/api/writing/scenes/{scene_id}", 200, sceneRow(bodyVersion, overrides));
}
function refused() {
  // No body on the wire: the status alone must carry the failure (the
  // hook's `!response.ok` guard — a populated error would pass without it).
  return reply.put("/api/writing/scenes/{scene_id}", 500, undefined);
}
/** The other tab saved first: the stamp moved, the stored scene rides the 409. */
function conflict() {
  return reply.put("/api/writing/scenes/{scene_id}", 409, {
    detail: { code: "scene_conflict", scene: sceneRow("v-other") },
  });
}

/** A PUT whose answer the test holds — the in-flight window. */
function deferred<T = ReturnType<typeof ok>>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((r) => {
    resolve = r;
  });
  return { promise, resolve };
}

function mount(version: string | null = null) {
  return renderHook(() => useAutosave(SCENE, CHAPTER, NOVEL, version));
}

/** Advance the fake clock inside act, so the debounce's async write and the
 *  status it sets are flushed into the render the assertions read. */
async function tick(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

beforeEach(() => {
  vi.useFakeTimers();
  setSaveStatus("idle");
  api.PUT.mockResolvedValue(ok());
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.clearAllMocks();
  queryClient.clear();
  setSaveStatus("idle");
});

describe("the debounce", () => {
  it("a keystroke engages saving at once, but the wire waits out the window", async () => {
    const { result } = mount();
    act(() => result.current.schedule("Ein neuer Satz."));
    expect(result.current.status).toBe("saving");
    expect(result.current.unsaved).toBe(true);
    expect(api.PUT).not.toHaveBeenCalled();
    await tick(AUTOSAVE_DELAY_MS - 1);
    expect(api.PUT).not.toHaveBeenCalled();
    await tick(1);
    expect(api.PUT).toHaveBeenCalledTimes(1);
    expect(api.PUT).toHaveBeenCalledWith("/api/writing/scenes/{scene_id}", {
      params: { path: { scene_id: SCENE } },
      body: { body: "Ein neuer Satz." },
    });
    expect(result.current.status).toBe("saved");
    expect(getSaveStatus()).toBe("saved");
  });

  it("a later keystroke restarts the window and the flush carries the latest body", async () => {
    const { result } = mount();
    act(() => result.current.schedule("alt"));
    await tick(400);
    act(() => result.current.schedule("neu"));
    await tick(400);
    expect(api.PUT).not.toHaveBeenCalled();
    await tick(400);
    expect(api.PUT).toHaveBeenCalledTimes(1);
    expect(api.PUT.mock.calls[0]![1].body).toEqual({ body: "neu" });
    expect(result.current.status).toBe("saved");
  });
});

describe("the flush", () => {
  it("settles the pending body immediately, without waiting out the debounce", async () => {
    const { result } = mount();
    act(() => result.current.schedule("sofort"));
    let outcome!: string;
    await act(async () => {
      outcome = await result.current.flush();
    });
    expect(outcome).toBe("saved");
    expect(api.PUT).toHaveBeenCalledTimes(1);
    expect(result.current.status).toBe("saved");
  });

  it("a clean hook flushes nothing", async () => {
    const { result } = mount();
    let outcome!: string;
    await act(async () => {
      outcome = await result.current.flush();
    });
    expect(outcome).toBe("clean");
    expect(api.PUT).not.toHaveBeenCalled();
  });

  it("a newer draft arriving mid-flight is not discarded — the flush carries it too", async () => {
    const gate = deferred();
    api.PUT.mockReturnValueOnce(gate.promise);
    const { result } = mount();
    act(() => result.current.schedule("erster"));
    let flushing!: Promise<string>;
    act(() => {
      flushing = result.current.flush();
    });
    await tick(0);
    expect(api.PUT).toHaveBeenCalledTimes(1);
    // A keystroke lands while the first PUT is on the wire.
    act(() => result.current.schedule("zweiter"));
    gate.resolve(ok());
    let outcome!: string;
    await act(async () => {
      outcome = await flushing;
    });
    expect(outcome).toBe("saved");
    expect(api.PUT).toHaveBeenCalledTimes(2);
    // The newer draft is written from the body the first answer landed.
    expect(api.PUT.mock.calls[1]![1].body).toEqual({
      body: "zweiter",
      expected_version: "v-next",
    });
    expect(result.current.status).toBe("saved");
  });
});

describe("the refused write", () => {
  it("names the failure, keeps the body, and only a landed retry clears it", async () => {
    api.PUT.mockImplementationOnce(strictReply(refused(), { params: { path: { scene_id: SCENE } }, body: { body: "verloren?" } }));
    const { result } = mount();
    act(() => result.current.schedule("verloren?"));
    await tick(AUTOSAVE_DELAY_MS);
    expect(result.current.status).toBe("failed");
    expect(getSaveStatus()).toBe("failed");
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect(
      (api.PUT.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(500);
    expect(api.PUT.mock.calls[0]![1].body).toEqual({ body: "verloren?" });
    // The body stays in memory: a retry carries it again.
    api.PUT.mockImplementationOnce(strictReply(ok(), { params: { path: { scene_id: SCENE } }, body: { body: "verloren?" } }));
    let outcome!: string;
    await act(async () => {
      outcome = await result.current.flush();
    });
    expect(outcome).toBe("saved");
    expect(api.PUT).toHaveBeenCalledTimes(2);
    expect(api.PUT.mock.calls[1]![1].body).toEqual({ body: "verloren?" });
    expect(api.PUT.mock.results[1]?.type).toBe("return");
    expect(
      (api.PUT.mock.results[1]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(200);
    expect(result.current.status).toBe("saved");
  });

  it("a keystroke after a failure keeps the failure named — no flicker", async () => {
    api.PUT.mockResolvedValueOnce(refused());
    const { result } = mount();
    act(() => result.current.schedule("erst"));
    await tick(AUTOSAVE_DELAY_MS);
    expect(result.current.status).toBe("failed");
    act(() => result.current.schedule("zweit"));
    expect(result.current.status).toBe("failed");
    api.PUT.mockResolvedValueOnce(ok());
    await tick(AUTOSAVE_DELAY_MS);
    expect(result.current.status).toBe("saved");
    const retryCall = api.PUT.mock.calls[1];
    expect(retryCall).toBeDefined();
    expect(retryCall![1].body).toEqual({ body: "zweit" });
  });

  it("a network throw is a failure too, not a crash", async () => {
    api.PUT.mockRejectedValueOnce(new Error("offline"));
    const { result } = mount();
    act(() => result.current.schedule("offline"));
    await tick(AUTOSAVE_DELAY_MS);
    expect(result.current.status).toBe("failed");
  });

  it("a 404 save keeps the local draft and reports failure", async () => {
    api.PUT.mockResolvedValueOnce({
      error: { detail: "scene not found" },
      response: new Response(null, { status: 404 }),
    });
    const { result } = mount();
    act(() => result.current.schedule("Draft ohne Szene."));
    await tick(AUTOSAVE_DELAY_MS);
    expect(result.current.status).toBe("failed");
    expect(getSaveStatus()).toBe("failed");
    expect(result.current.currentText()).toBe("Draft ohne Szene.");
    expect(result.current.unsaved).toBe(true);
    expect(result.current.documentConflict()).toBe(false);
    // A retry carries the kept draft again; nothing was acknowledged.
    api.PUT.mockResolvedValueOnce(refused());
    let outcome!: string;
    await act(async () => {
      outcome = await result.current.flush();
    });
    expect(outcome).toBe("failed");
    expect(api.PUT.mock.calls[1]![1].body).toEqual({ body: "Draft ohne Szene." });
  });
});

describe("discard and stale answers", () => {
  it("discard drops the draft and rests at idle; a late answer is stale", async () => {
    const gate = deferred();
    api.PUT.mockReturnValueOnce(gate.promise);
    const { result } = mount();
    act(() => result.current.schedule("weg damit"));
    let flushing!: Promise<string>;
    act(() => {
      flushing = result.current.flush();
    });
    await tick(0);
    act(() => result.current.discard());
    expect(result.current.status).toBe("idle");
    expect(getSaveStatus()).toBe("idle");
    gate.resolve(ok());
    let outcome!: string;
    await act(async () => {
      outcome = await flushing;
    });
    expect(outcome).toBe("stale");
    expect(result.current.status).toBe("idle");
  });
});

describe("the stale body (two tabs, one scene)", () => {
  it("a save carries the prose stamp it was written from", async () => {
    const { result } = mount("v1");
    act(() => result.current.schedule("Ein neuer Satz."));
    await tick(AUTOSAVE_DELAY_MS);
    const savedCall = api.PUT.mock.calls[0];
    expect(savedCall).toBeDefined();
    expect(savedCall![1].body).toEqual({
      body: "Ein neuer Satz.",
      expected_version: "v1",
    });
  });

  it("a moved stamp is a named conflict: the draft is kept, the server copy is not adopted", async () => {
    const strictConflict = strictReply(conflict(), { params: { path: { scene_id: SCENE } }, body: { body: "Meine Fassung.", expected_version: "v1" } });
    api.PUT.mockImplementationOnce(strictConflict);
    const { result } = mount("v1");
    act(() => result.current.schedule("Meine Fassung."));
    await tick(AUTOSAVE_DELAY_MS);
    expect(result.current.status).toBe("failed");
    expect(result.current.conflict).toBe(true);
    expect(api.PUT.mock.calls[0]![1].body).toEqual({ body: "Meine Fassung.", expected_version: "v1" });
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect(
      (api.PUT.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(409);
    // The same answer is readable in the tick the flush settled, for the
    // page's split confirm.
    expect(result.current.documentConflict()).toBe(true);
    // The draft stays in memory, still written from the old stamp: a plain
    // retry must not turn into a silent overwrite of the other tab's words.
    api.PUT.mockImplementationOnce(strictConflict);
    await act(async () => {
      await result.current.flush();
    });
    const retryCall = api.PUT.mock.calls[1];
    expect(retryCall).toBeDefined();
    expect(retryCall![1].body).toEqual({
      body: "Meine Fassung.",
      expected_version: "v1",
    });
    expect(api.PUT.mock.results[1]?.type).toBe("return");
    expect(
      (api.PUT.mock.results[1]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(409);
    expect(result.current.conflict).toBe(true);
  });

  it("a conflict landing after the scene switch stays the old document's — the new one is untouched", async () => {
    // The retired generation's 409 reaches the store as nothing: the new
    // document never raises the conflict face or a failed save for it.
    const gate = deferred<ReturnType<typeof conflict>>();
    api.PUT.mockReturnValueOnce(gate.promise);
    const { result, rerender } = renderHook(
      ({ sceneId }) => useAutosave(sceneId, CHAPTER, NOVEL),
      { initialProps: { sceneId: SCENE } },
    );
    await tick(0);
    act(() => result.current.schedule("Der Konflikt."));
    await tick(AUTOSAVE_DELAY_MS);
    expect(api.PUT).toHaveBeenCalledTimes(1);
    await act(async () => {
      rerender({ sceneId: "s2" });
    });
    gate.resolve(conflict());
    await tick(0);
    expect(result.current.conflict).toBe(false);
    expect(result.current.status).not.toBe("failed");
  });

  it("a background refetch does not hand the stale document a newer stamp", async () => {
    // The page may refetch after another tab's save while this editor still
    // holds the old document. Adopting that stamp would let the stale body
    // win silently — the very race the guard exists for.
    const { result, rerender } = renderHook(
      (props: { version: string; epoch: string }) =>
        useAutosave(SCENE, CHAPTER, NOVEL, props.version, props.epoch),
      { initialProps: { version: "v1", epoch: "desk" } },
    );
    rerender({ version: "v-other", epoch: "desk" });
    act(() => result.current.schedule("Meine Fassung."));
    await tick(AUTOSAVE_DELAY_MS);
    const savedCall = api.PUT.mock.calls[0];
    expect(savedCall).toBeDefined();
    expect(savedCall![1].body).toEqual({
      body: "Meine Fassung.",
      expected_version: "v1",
    });
  });

  it("a document re-initialized from a fresh read (the zen swap) adopts its stamp", async () => {
    const { result, rerender } = renderHook(
      (props: { version: string; epoch: string }) =>
        useAutosave(SCENE, CHAPTER, NOVEL, props.version, props.epoch),
      { initialProps: { version: "v1", epoch: "desk" } },
    );
    rerender({ version: "v-zen", epoch: "zen" });
    act(() => result.current.schedule("Aus dem frischen Dokument."));
    await tick(AUTOSAVE_DELAY_MS);
    const savedCall = api.PUT.mock.calls[0];
    expect(savedCall).toBeDefined();
    expect(savedCall![1].body).toEqual({
      body: "Aus dem frischen Dokument.",
      expected_version: "v-zen",
    });
  });

  it("an undo that restores the same scene re-captures the stamp on its epoch", async () => {
    // The scene id does not change when an undo restores the row the user is
    // already editing; only the document epoch marks the re-initialization.
    const { result, rerender } = renderHook(
      (props: { version: string; epoch: string }) =>
        useAutosave(SCENE, CHAPTER, NOVEL, props.version, props.epoch),
      { initialProps: { version: "v-split", epoch: "desk:0" } },
    );
    rerender({ version: "v-restored", epoch: "desk:1" });
    act(() => result.current.schedule("Der wiederhergestellte Text."));
    await tick(AUTOSAVE_DELAY_MS);
    const savedCall = api.PUT.mock.calls[0];
    expect(savedCall).toBeDefined();
    expect(savedCall![1].body).toEqual({
      body: "Der wiederhergestellte Text.",
      expected_version: "v-restored",
    });
  });

  it("a draft typed before the epoch bump is retired with the old stamp — never written under the new one", async () => {
    // The accept race: the writer types while an accept is in flight; the
    // accept lands, the epoch bumps and the hook adopts the accept's stamp.
    // The pre-accept draft must die with the old document — sent under the
    // new stamp the CAS would pass and the accepted text would silently
    // revert to the pre-accept body.
    const { result, rerender } = renderHook(
      (props: { version: string; epoch: string }) =>
        useAutosave(SCENE, CHAPTER, NOVEL, props.version, props.epoch),
      { initialProps: { version: "v1", epoch: "desk:0" } },
    );
    act(() => result.current.schedule("Getippt vor dem Accept."));
    expect(result.current.status).toBe("saving");
    rerender({ version: "v-accepted", epoch: "desk:1" });
    // The retirement's other half: the engaged status does not stand on
    // the new document (an in-flight `stale` answer touches neither).
    expect(result.current.status).toBe("idle");
    await tick(AUTOSAVE_DELAY_MS + 50);
    expect(api.PUT).not.toHaveBeenCalled();
    await act(async () => {
      await result.current.flush();
    });
    expect(api.PUT).not.toHaveBeenCalled();

    // The counter-probe: a draft typed into the NEW document after the bump
    // saves exactly as before, under the adopted stamp — the retirement
    // costs the re-initialization nothing (the zen/undo cases above).
    act(() => result.current.schedule("Im neuen Dokument getippt."));
    await tick(AUTOSAVE_DELAY_MS);
    const savedCall = api.PUT.mock.calls[0];
    expect(savedCall).toBeDefined();
    expect(savedCall![1].body).toEqual({
      body: "Im neuen Dokument getippt.",
      expected_version: "v-accepted",
    });
  });
  it("a standing conflict face falls with the document — the restored body shows no stale conflict", async () => {
    const { result, rerender } = renderHook(
      (props: { version: string; epoch: string }) =>
        useAutosave(SCENE, CHAPTER, NOVEL, props.version, props.epoch),
      { initialProps: { version: "v1", epoch: "desk:0" } },
    );
    api.PUT.mockResolvedValueOnce(conflict());
    act(() => result.current.schedule("Meine Fassung."));
    await tick(AUTOSAVE_DELAY_MS);
    expect(result.current.conflict).toBe(true);
    expect(result.current.status).toBe("failed");

    // The undo restores the row (epoch bump): the conflict belonged to the
    // pre-undo document and must not stand on the restored one.
    rerender({ version: "v-restored", epoch: "desk:1" });
    expect(result.current.conflict).toBe(false);
    expect(result.current.status).toBe("idle");

    // And a normal draft after the change is untouched by the reset: it
    // engages and lands under the restored stamp exactly as before.
    act(() => result.current.schedule("Nach dem Undo getippt."));
    expect(result.current.status).toBe("saving");
    await tick(AUTOSAVE_DELAY_MS);
    const savedCall = api.PUT.mock.calls[1];
    expect(savedCall).toBeDefined();
    expect(savedCall![1].body).toEqual({
      body: "Nach dem Undo getippt.",
      expected_version: "v-restored",
    });
  });
  it("the overwrite is the explicit unconditional write and adopts the landed stamp", async () => {
    api.PUT.mockResolvedValueOnce(conflict());
    const { result } = mount("v1");
    act(() => result.current.schedule("Meine Fassung."));
    await tick(AUTOSAVE_DELAY_MS);
    expect(result.current.conflict).toBe(true);
    api.PUT.mockResolvedValueOnce(ok("v2"));
    await act(async () => {
      await result.current.overwrite();
    });
    const overwriteCall = api.PUT.mock.calls[1];
    expect(overwriteCall).toBeDefined();
    expect(overwriteCall![1].body).toEqual({ body: "Meine Fassung." });
    expect(result.current.conflict).toBe(false);
    expect(result.current.status).toBe("saved");
    // The next save carries the landed stamp, not the stale one.
    act(() => result.current.schedule("Weiter."));
    await tick(AUTOSAVE_DELAY_MS);
    const nextCall = api.PUT.mock.calls[2];
    expect(nextCall).toBeDefined();
    expect(nextCall![1].body).toEqual({
      body: "Weiter.",
      expected_version: "v2",
    });
  });
});

describe("the read family and the chrome seam", () => {
  it("a landed save invalidates the scenes key beside the shelf family", async () => {
    const spy = vi.spyOn(queryClient, "invalidateQueries");
    const { result } = mount();
    act(() => result.current.schedule("Wörter"));
    await tick(AUTOSAVE_DELAY_MS);
    const keys = spy.mock.calls.map((call) => call[0]?.queryKey);
    expect(keys).toContainEqual(["scenes", CHAPTER]);
    expect(keys).toContainEqual(["chapters", NOVEL]);
    expect(keys).toContainEqual(["novels"]);
    expect(keys).toContainEqual(["activity"]);
    expect(keys).toContainEqual(sceneVersionsKey(SCENE));
    expect(keys).toContainEqual(sceneDiffKeyPrefix(SCENE));
    expect(keys).toContainEqual(sceneCommentsKey(SCENE));
    spy.mockRestore();
  });

  it("a save landing after the scene switch updates the retired target's cached row and invalidates its read family, not the current scene's", async () => {
    const oldRow = sceneRow("v-old", { body: "Alte Fassung.", wordCount: 1 });
    const landedRow = sceneRow("v-landed", { body: "Neue Fassung.", wordCount: 3 });
    const sibling = sceneRow("v-sibling", { id: "s3", body: "Nachbar.", wordCount: 2 });
    const currentRow = sceneRow("v-current", {
      id: SCENE_2,
      chapterId: CHAPTER_2,
      body: "Aktuell.",
      wordCount: 1,
    });
    queryClient.setQueryData(["scenes", CHAPTER], [oldRow, sibling]);
    queryClient.setQueryData(["scenes", CHAPTER_2], [currentRow]);
    const spy = vi.spyOn(queryClient, "invalidateQueries");
    const gate = deferred();
    api.PUT.mockReturnValueOnce(gate.promise);
    const { result, rerender } = renderHook(
      ({ sceneId, chapterId, novelId }) => useAutosave(sceneId, chapterId, novelId),
      { initialProps: { sceneId: SCENE, chapterId: CHAPTER, novelId: NOVEL } },
    );
    act(() => result.current.schedule("Der Nachsatz."));
    await tick(AUTOSAVE_DELAY_MS);
    expect(api.PUT).toHaveBeenCalledTimes(1);
    await act(async () => {
      rerender({ sceneId: SCENE_2, chapterId: CHAPTER_2, novelId: NOVEL_2 });
    });
    gate.resolve(ok("v-landed", { body: "Neue Fassung.", wordCount: 3 }));
    await tick(0);
    const cached = queryClient.getQueryData<ReturnType<typeof sceneRow>[]>(["scenes", CHAPTER]);
    expect(cached).toBeDefined();
    expect(cached![0]).toEqual(landedRow);
    expect(cached![1]).toEqual(sibling);
    expect(cached![1]).toBe(sibling);
    // The current document's chapter list is untouched by the stale attempt.
    expect(queryClient.getQueryData(["scenes", CHAPTER_2])).toEqual([currentRow]);
    const keys = spy.mock.calls.map((call) => call[0]?.queryKey);
    expect(keys).toContainEqual(["scenes", CHAPTER]);
    expect(keys).toContainEqual(["chapters", NOVEL]);
    expect(keys).toContainEqual(["novels"]);
    expect(keys).toContainEqual(["activity"]);
    expect(keys).toContainEqual(sceneVersionsKey(SCENE));
    expect(keys).toContainEqual(sceneDiffKeyPrefix(SCENE));
    expect(keys).toContainEqual(sceneCommentsKey(SCENE));
    // The stale attempt belongs to the abandoned document: the new
    // document's scene/chapter keys and version families are never
    // invalidated by it. The novel/activity keys are shared and harmless.
    expect(keys).not.toContainEqual(["scenes", CHAPTER_2]);
    expect(keys).not.toContainEqual(["chapters", NOVEL_2]);
    expect(keys).not.toContainEqual(sceneVersionsKey(SCENE_2));
    expect(keys).not.toContainEqual(sceneDiffKeyPrefix(SCENE_2));
    expect(keys).not.toContainEqual(sceneCommentsKey(SCENE_2));
    spy.mockRestore();
  });

  it("the store mirrors the live state and rests at idle when the hook goes away", async () => {
    const { result, unmount } = mount();
    act(() => result.current.schedule("Spiegel"));
    expect(getSaveStatus()).toBe("saving");
    await tick(AUTOSAVE_DELAY_MS);
    expect(getSaveStatus()).toBe("saved");
    unmount();
    expect(getSaveStatus()).toBe("idle");
  });

  it("a hidden tab flushes the pending body now — a visible one does not", async () => {
    const { result } = mount();
    act(() => result.current.schedule("Tab weg"));
    expect(api.PUT).not.toHaveBeenCalled();
    // A visible tab's visibilitychange must not force the flush.
    await act(async () => {
      document.dispatchEvent(new Event("visibilitychange"));
    });
    expect(api.PUT).not.toHaveBeenCalled();
    // The tab goes hidden: the pending body flushes at once.
    Object.defineProperty(document, "visibilityState", { value: "hidden", configurable: true });
    await act(async () => {
      document.dispatchEvent(new Event("visibilitychange"));
    });
    expect(api.PUT).toHaveBeenCalledTimes(1);
    expect(api.PUT.mock.calls[0]![1].body).toEqual({ body: "Tab weg" });
    delete (document as { visibilityState?: unknown }).visibilityState;
  });
});

it("names degraded local protection when this device has no draft storage", async () => {
  const {result} = mount();
  await act(async () => {});
  expect(result.current.localStatus).toBe("degraded");
});

it("reports unavailable local storage independently of saving after a document switch", async () => {
  const {result,rerender}=renderHook((id:string)=>useAutosave(id,CHAPTER,NOVEL,"v1"),{initialProps:SCENE});
  act(()=>result.current.schedule("offline"));
  await tick(1);
  expect(result.current.localStatus).toBe("degraded");
  expect(result.current.unsaved).toBe(true);
  rerender("another");
  expect(result.current.unsaved).toBe(false);
  act(()=>result.current.schedule("next"));
  await tick(AUTOSAVE_DELAY_MS);
  expect(result.current.status).toBe("saved");
  expect(result.current.localStatus).toBe("degraded");
});

it("does not mistake an identical retyped generation for the sent one", async () => {
  const gate = deferred();
  api.PUT.mockReturnValueOnce(gate.promise);
  const { result } = mount("base");
  act(() => result.current.schedule("same"));
  await tick(AUTOSAVE_DELAY_MS);
  act(() => {
    result.current.schedule("other");
    result.current.schedule("same");
  });
  gate.resolve(ok("v-new"));
  await tick(0);
  expect(api.PUT).toHaveBeenCalledTimes(2);
  expect(api.PUT.mock.calls[1]![1].body).toEqual({body:"same", expected_version:"v-new"});
});

it("covers the exact sent snapshot even when a newer generation overtakes it", async () => {
  const gate = deferred();
  api.PUT.mockReturnValueOnce(gate.promise);
  const { result } = mount("base");
  act(() => result.current.schedule("erste Fassung"));
  await tick(AUTOSAVE_DELAY_MS);
  act(() => result.current.schedule("zweite Fassung"));
  gate.resolve(ok("v-new"));
  await tick(0);
  await tick(AUTOSAVE_DELAY_MS);
  expect(api.PUT).toHaveBeenCalledTimes(2);
  expect(api.PUT.mock.calls[1]![1].body).toEqual({
    body: "zweite Fassung",
    expected_version: "v-new",
  });
});
