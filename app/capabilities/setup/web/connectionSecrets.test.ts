// @vitest-environment node
/**
 * The wizard's secrets store, as a unit: the four verbs and their contract —
 * `set` merges, `peek` reads a copy (no caller mutates the store behind the
 * module's back), `take` reads-and-clears for the provisioning step, `reset`
 * empties without handing anything out. Nothing here persists; a fresh
 * import is an empty store.
 */
import { describe, expect, it } from "vitest";

import { peekSecrets, resetSecrets, setSecrets, takeSecrets } from "./connectionSecrets";

describe("the connection secrets store", () => {
  it("starts empty and reset empties it without handing anything out", () => {
    resetSecrets();
    expect(peekSecrets()).toEqual({ ready: false });

    setSecrets({ llmKey: "sk-1", ready: true });
    resetSecrets();
    expect(peekSecrets()).toEqual({ ready: false });
  });

  it("set merges a patch and peek reads a copy, not the store", () => {
    resetSecrets();
    setSecrets({ llmKey: "sk-2" });

    const seen = peekSecrets();
    expect(seen.llmKey).toBe("sk-2");
    // A mutation of the answer leaves the store alone — writes go through set.
    seen.llmKey = "sk-forged";
    seen.ready = true;
    expect(peekSecrets()).toEqual({ llmKey: "sk-2", ready: false });
  });

  it("take reads-and-clears — nothing outlives the provisioning step's read", () => {
    resetSecrets();
    setSecrets({ llmKey: "sk-3", embedKey: "sk-4", ready: true });

    expect(takeSecrets()).toEqual({ llmKey: "sk-3", embedKey: "sk-4", ready: true });
    expect(peekSecrets()).toEqual({ ready: false });
    // A second take finds nothing: the hand-off is one-shot.
    expect(takeSecrets()).toEqual({ ready: false });
  });

  it("a key field patched with undefined clears it; a patch that leaves the field out keeps it", () => {
    resetSecrets();
    setSecrets({ llmKey: "sk-5", embedKey: "sk-6" });

    // The key field emptied again: the explicit undefined clears the stored
    // value — this store's patch may carry undefined on purpose, to clear it.
    setSecrets({ llmKey: undefined });
    expect(peekSecrets().llmKey).toBeUndefined();
    expect(peekSecrets().embedKey).toBe("sk-6");

    // A patch that does not name the field keeps the stored one — the walk
    // back to a step must not wipe what its own field typed.
    setSecrets({ ready: true });
    expect(peekSecrets().embedKey).toBe("sk-6");
    expect(peekSecrets().ready).toBe(true);
  });
});
