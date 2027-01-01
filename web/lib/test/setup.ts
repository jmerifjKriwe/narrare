import { afterEach } from "vitest";
import { cleanup } from "@testing-library/react";

import { preloadCatalogs } from "./catalogs";

// jsdom implements no scrolling, and a dependency calls window.scrollTo while
// a component mounts; without this every call printed jsdom's "Not
// implemented: Window's scrollTo() method". No test under web/ or app/ reads a
// scroll position, so the no-op hides no behaviour. The guard keeps the node
// environment's tests — which have no window — running.
if (typeof window !== "undefined") {
  window.scrollTo = () => {};
  // jsdom through 31.x implements no element scrolling: scrollIntoView is
  // undefined while TanStack Router's hash restoration and the knowledge
  // dock's card reveal call it. The no-op hides no tested scroll position.
  window.Element.prototype.scrollIntoView = () => {};

  // Deterministic media-query baseline. jsdom 31 ships a real matchMedia
  // backed by a fixed 1024x768 viewport; the suite's contract is the jsdom-30
  // one — no query matches by default — so every query gets a stable,
  // event-able no-match list. Tests that drive a breakpoint or reduced motion
  // stub matchMedia themselves with vi.stubGlobal; unstubGlobals restores this
  // baseline after each test.
  window.matchMedia = (query: string): MediaQueryList => {
    const listeners = new Set<(event: Event) => void>();
    const list = {
      media: query,
      matches: false,
      onchange: null,
      addEventListener: (
        _type: string,
        listener: EventListenerOrEventListenerObject | null,
      ) => {
        if (typeof listener === "function") {
          listeners.add(listener as (event: Event) => void);
        }
      },
      removeEventListener: (
        _type: string,
        listener: EventListenerOrEventListenerObject | null,
      ) => {
        if (typeof listener === "function") {
          listeners.delete(listener as (event: Event) => void);
        }
      },
      dispatchEvent: (event: Event) => {
        for (const listener of [...listeners]) listener(event);
        return true;
      },
      addListener: (
        listener: ((this: MediaQueryList, ev: MediaQueryListEvent) => unknown) | null,
      ) => {
        if (listener) listeners.add(listener as unknown as (event: Event) => void);
      },
      removeListener: (
        listener: ((this: MediaQueryList, ev: MediaQueryListEvent) => unknown) | null,
      ) => {
        if (listener) listeners.delete(listener as unknown as (event: Event) => void);
      },
    } as MediaQueryList;
    return list;
  };
}

// Every test reads a language's real catalog through the bed; the store
// starts preloaded so no test accidentally proves the fallback it is not
// testing.
preloadCatalogs();

// RTL's automatic cleanup is inert without Vitest globals, so it is
// registered explicitly here and must not be deleted as redundant.
afterEach(cleanup);
