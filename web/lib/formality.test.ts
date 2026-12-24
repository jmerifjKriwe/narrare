// @vitest-environment jsdom
/**
 * The formality register. A denied store — an opaque origin (the app inside a
 * sandboxed iframe) or a hardened browser profile — must not kill the boot:
 * main.tsx adopts the stored register before anything renders, so the boot
 * read and the choice write survive refusal. The refusal shape matters: the
 * ACCESSOR throws, so even `typeof localStorage` throws — only a try/catch
 * around the bare read survives it.
 */
import { afterEach, describe, expect, it } from "vitest";

import { activeFormality, adoptStoredFormality, applyFormality, subscribeFormality } from "./formality";

const KEY = "narrare.formality";

const originalStorage = Object.getOwnPropertyDescriptor(globalThis, "localStorage");

function stubStorage(get: () => unknown): void {
  Object.defineProperty(globalThis, "localStorage", { configurable: true, get });
}

function storeWith(value: string | null): void {
  stubStorage(() => ({
    getItem: (key: string) => (key === KEY ? value : null),
    setItem: () => undefined,
    removeItem: () => undefined,
  }));
}

function refuseStorage(): void {
  // The real refusal is the ACCESSOR: a sandboxed document throws the
  // SecurityError when the property is read, before any method runs.
  stubStorage(() => {
    throw new DOMException("denied", "SecurityError");
  });
}

afterEach(() => {
  if (originalStorage) Object.defineProperty(globalThis, "localStorage", originalStorage);
  else Reflect.deleteProperty(globalThis, "localStorage");
  applyFormality("informal");
  localStorage.clear();
});

describe("formality", () => {
  it("starts informal", () => {
    expect(activeFormality()).toBe("informal");
  });

  it("announces a change to every subscriber", () => {
    let heard = 0;
    const unsubscribe = subscribeFormality(() => {
      heard += 1;
    });

    applyFormality("formal");
    unsubscribe();
    applyFormality("informal");

    expect(activeFormality()).toBe("informal");
    expect(heard).toBe(1);
  });

  it("persists the choice", () => {
    applyFormality("formal");

    expect(localStorage.getItem(KEY)).toBe("formal");
  });

  it("adopts a stored choice", () => {
    localStorage.setItem(KEY, "formal");

    adoptStoredFormality();

    expect(activeFormality()).toBe("formal");
  });

  it("ignores a stored value that is not a register", () => {
    localStorage.setItem(KEY, "shouty");

    adoptStoredFormality();

    expect(activeFormality()).toBe("informal");
  });
});

describe("the register against a denied store", () => {
  it("survives a denied store at boot — the app still speaks", () => {
    refuseStorage();
    expect(() => adoptStoredFormality()).not.toThrow();
    expect(activeFormality()).toBe("informal");
  });

  it("survives a denied store when the reader chooses — the applied register stands", () => {
    refuseStorage();
    expect(() => applyFormality("formal")).not.toThrow();
    expect(activeFormality()).toBe("formal");
  });

  it("still adopts the stored register when the store answers", () => {
    storeWith("formal");
    adoptStoredFormality();
    expect(activeFormality()).toBe("formal");
  });
});
