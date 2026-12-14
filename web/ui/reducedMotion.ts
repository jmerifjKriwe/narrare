import { useEffect, useState } from "react";

/**
 * The primitive-level reduced-motion door (D4): CSS cannot reach
 * JS-driven motion, so a component that moves things from JavaScript
 * asks here. The one global guard in `globals.css` still owns every
 * CSS animation and transition; this hook never replaces it.
 *
 * No `matchMedia` (jsdom, very old engines) reads as "full motion" and
 * never throws — the ChromeFrame desk-query precedent.
 */
const QUERY = "(prefers-reduced-motion: reduce)";

export function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = useState<boolean>(() =>
    typeof window.matchMedia === "function" ? window.matchMedia(QUERY).matches : false,
  );
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const query = window.matchMedia(QUERY);
    const onChange = () => setReduced(query.matches);
    onChange();
    query.addEventListener("change", onChange);
    return () => query.removeEventListener("change", onChange);
  }, []);
  return reduced;
}