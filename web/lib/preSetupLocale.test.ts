// @vitest-environment jsdom
/**
 * The pre-setup locale mirror. A denied store — an opaque origin (the app
 * inside a sandboxed iframe) — must not kill the boot: the shell's root
 * reads the mirror when the settings row holds no language, and the
 * accessor itself throws there (a bare `typeof localStorage` throws too).
 */
import { afterEach, describe, expect, it } from "vitest";

import { readPreSetupLocale, storePreSetupLocale } from "./preSetupLocale";

const originalStorage = Object.getOwnPropertyDescriptor(globalThis, "localStorage");

function refuseStorage(): void {
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    get() {
      throw new DOMException("denied", "SecurityError");
    },
  });
}

afterEach(() => {
  if (originalStorage) Object.defineProperty(globalThis, "localStorage", originalStorage);
  else Reflect.deleteProperty(globalThis, "localStorage");
  localStorage.clear();
});

describe("the pre-setup locale mirror against a denied store", () => {
  it("reads null instead of throwing at boot", () => {
    refuseStorage();
    expect(() => readPreSetupLocale()).not.toThrow();
    expect(readPreSetupLocale()).toBeNull();
  });

  it("keeps the applied choice when the write is refused", () => {
    refuseStorage();
    expect(() => storePreSetupLocale("en")).not.toThrow();
  });

  it("still reads a stored choice when the store answers", () => {
    localStorage.setItem("narrare.locale.preSetup", "fr");
    expect(readPreSetupLocale()).toBe("fr");
  });
});
