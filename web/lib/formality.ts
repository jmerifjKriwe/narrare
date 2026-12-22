/**
 * The register the interface addresses the reader in.
 *
 * German and French distinguish a familiar register (du, tu) from a neutral
 * one (Sie, vous); English has no such choice. The base catalogs keep the
 * product's default register — familiar (du, tu) — and a sparse overlay
 * carries only the strings whose formal wording differs. The French writing
 * catalog's older corpus keeps the neutral (vous) register in its base, so
 * its formal overlay carries no writing keys. The choice is local to the
 * browser: it never leaves this device and never reaches a prompt.
 */

export type Formality = "informal" | "formal";

const STORAGE_KEY = "narrare.formality";

function isFormality(value: string | null): value is Formality {
  return value === "informal" || value === "formal";
}

let active: Formality = "informal";
const listeners = new Set<() => void>();

/** The register `t()` renders in. */
export function activeFormality(): Formality {
  return active;
}

export function subscribeFormality(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function announce(next: Formality): void {
  if (next === active) return;
  active = next;
  for (const listener of listeners) listener();
}

/** A choice made in the UI, applied immediately and remembered locally. */
export function applyFormality(next: Formality): void {
  announce(next);
  try {
    localStorage.setItem(STORAGE_KEY, next);
  } catch {
    /* A blocked store costs the memory, never the register on screen. A
       denied store throws on the bare read (an opaque origin's accessor
       throws before any method runs — `typeof` cannot guard that), and a
       missing store throws ReferenceError; both are catchable. */
  }
}

/** The stored choice, read once at boot; an unknown value keeps the default. */
export function adoptStoredFormality(): void {
  let stored: string | null;
  try {
    stored = localStorage.getItem(STORAGE_KEY);
  } catch {
    // A denied store — an opaque origin, a hardened browser — keeps the
    // default register. The boot reads this before anything renders: a
    // throw here would white-screen the whole app (#1519's Zen face).
    return;
  }
  if (isFormality(stored)) announce(stored);
}
