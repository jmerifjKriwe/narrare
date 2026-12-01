/**
 * The shell's one pending face (#1034): a visible line and a turning mark
 * for the eye, and a hidden polite live region for the reader. The region
 * mounts empty and takes its sentence after mount — a live region mounted
 * populated never speaks (#900's class), so the wait is announced as a
 * change, not only found by a reader who goes looking.
 *
 * The shell uses it twice: the boot gate before the settings row and its
 * catalog resolve, and the one Suspense boundary that carries every lazily
 * loaded capability page. Neither may ever stand as a blank root.
 */
import { useEffect, useState } from "react";

export function ShellStatus({ label, testId }: { label: string; testId: string }) {
  const [spoken, setSpoken] = useState("");
  useEffect(() => {
    setSpoken(label);
  }, [label]);
  return (
    <div data-testid={testId} className="flex flex-col items-center gap-3 px-8 py-10 text-center">
      <span
        aria-hidden="true"
        className="h-5 w-5 animate-spin rounded-full border-2 border-border border-t-primary"
      />
      {/* The visible line is for the eye; the region below is the reader's
          copy — one sentence, spoken once, never read twice. */}
      <p aria-hidden="true" className="text-body text-muted">
        {label}
      </p>
      <span role="status" aria-live="polite" className="sr-only">
        {spoken}
      </span>
    </div>
  );
}
