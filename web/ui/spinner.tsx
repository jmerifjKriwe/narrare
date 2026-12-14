import { usePrefersReducedMotion } from "./reducedMotion";

/**
 * The shell's one turning mark (Task 4): a ring with one transparent
 * quarter, turning — the knowledge/planning dialog spinners generalised.
 * No glyph of its own; the motion is the mark. Under a reduced-motion
 * preference the ring stands still (D4 primitive level); the global CSS
 * guard collapses the spin the same way for every other animated face.
 */
export function Spinner({ className }: { className?: string }) {
  const reduced = usePrefersReducedMotion();
  return (
    <span
      aria-hidden="true"
      className={`inline-block h-3.5 w-3.5 shrink-0 rounded-full border border-current border-t-transparent ${
        reduced ? "" : "animate-spin"
      } ${className ?? ""}`}
    />
  );
}