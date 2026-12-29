/**
 * Zen timer and focus seams, split out of workspace.ts: the pomodoro
 * timer, sentence spans, session word count and the desk/editor focus
 * request flags the workspace chrome coordinates through.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { countWords } from "@shell/lib/words";


// --- The zen seam (W4 Task 18) ----------------------------------------------
//
// The frontend-real pieces of the zen draft (D6): the sentence geometry the
// Satz-Fokus dims by, the session-only pomodoro and the session word delta.
// The timer keeps NOTHING — no storage write, no server row (design §12:
// „Zen timer is session-only"); its whole lifetime is the zen spell, and a
// re-entry starts fresh. The counters' today half reads the activity
// aggregate at the page (the ring's own source); the session half is the
// live net delta since entry — the shared whitespace rule counts, the same
// figure the server derives. The dimming itself rides the editor's
// decoration plugin (SceneEditor); the presets' geometry lives here, pure
// and testable without ProseMirror.

/** The three focus presets the draft's segment control draws. */
export type ZenFocusMode = "paragraph" | "sentence" | "normal";


/** The pomodoro's span — the classic 25 minutes. The draft's „18:42" is a
 *  mock mid-count; the session starts full. */
export const POMODORO_SECONDS = 25 * 60;


/** The timer's face: minutes and seconds, two digits each. */
export function formatClock(totalSeconds: number): string {
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}


/**
 * The text's sentences as half-open spans — the Satz-Fokus's geometry. A
 * sentence ends at a run of terminal punctuation (. ! ? …) followed by the
 * closing quotes that belong to it (the German „…" face included) and then
 * whitespace or the end; the whitespace BETWEEN sentences belongs to no
 * span. Text without a terminal is one sentence — the whole span. Empty or
 * whitespace-only text carries none. A simple honest splitter: no
 * abbreviation dictionary (a „z. B." reads as a boundary — the draft draws
 * no abbreviation rule, and a guessed one would dim the wrong words).
 */
export function sentenceSpans(text: string): Array<readonly [number, number]> {
  const spans: Array<readonly [number, number]> = [];
  // One terminal plus its trailing closers keeps the scan linear on a
  // terminal run — no nested quantifier to rescan the run.
  const terminal = /[.!?…][»"“”'’)\]]*(?=\s|$)/g;
  let start = 0;
  let match = terminal.exec(text);
  while (match !== null) {
    const end = match.index + match[0].length;
    if (text.slice(start, end).trim() !== "") spans.push([start, end]);
    start = end;
    while (start < text.length) {
      const ch = text[start];
      if (ch === undefined || !/\s/.test(ch)) break;
      start += 1;
    }
    terminal.lastIndex = start;
    match = terminal.exec(text);
  }
  if (start < text.length && text.slice(start).trim() !== "") spans.push([start, text.length]);
  return spans;
}


/**
 * The sentence the caret sits in — end-inclusive (the boundary right after
 * the terminal keeps the sentence just ended). An offset in the whitespace
 * between sentences keeps the PREVIOUS one: the writer just finished it.
 * No text, no sentence — null, never an invented span.
 */
export function activeSentence(text: string, offset: number): readonly [number, number] | null {
  const spans = sentenceSpans(text);
  if (spans.length === 0) return null;
  for (const span of spans) {
    if (offset >= span[0] && offset <= span[1]) return span;
  }
  const firstSpan = spans[0];
  if (firstSpan === undefined) return null;
  let best = firstSpan;
  for (const span of spans) {
    if (span[1] <= offset) best = span;
  }
  return best;
}


/** The pomodoro's state — the session's own, never stored. */
export interface ZenTimer {
  /** The seconds left on the clock. */
  remaining: number;
  /** Whether the clock is running. */
  running: boolean;
  /** The span is spent — the clock rests at zero. */
  done: boolean;
  /** Pause a running clock, resume a held one; a spent span starts fresh. */
  toggle: () => void;
  /** The full span again, running — the draft's start affordance. */
  reset: () => void;
}


/**
 * The session-only pomodoro (D6, design §12): starts full and running —
 * the draft's timer is already on when the room opens — rests at zero
 * (never negative), and keeps nothing: no localStorage, no sessionStorage,
 * no server row. The hook's lifetime IS the session; the zen surface mounts
 * it on entry and unmounts it on exit, so a re-entry starts a fresh span by
 * construction.
 *
 * The remaining time reads a WALL-CLOCK DEADLINE, never the tick count
 * (the Codacy drift fix): interval callbacks are throttled in background
 * tabs and stop across a machine sleep — counting them would stretch the
 * session past its span. The tick only re-renders the time the deadline
 * already names; pause holds the exact remaining span and resume rebuilds
 * the deadline from it, so a sleep while held spends nothing.
 */
export function useZenTimer(): ZenTimer {
  const [remaining, setRemaining] = useState(POMODORO_SECONDS);
  const [running, setRunning] = useState(true);
  const done = remaining === 0;
  // The instant the span ends (Date.now() ms). Rebuilt on resume/reset,
  // never advanced by a tick — the clock is the authority.
  const deadline = useRef(Date.now() + POMODORO_SECONDS * 1000);
  // The exact span held at pause (ms) — null while running.
  const held = useRef<number | null>(null);

  useEffect(() => {
    if (!running || done) return;
    const id = window.setInterval(() => {
      setRemaining(Math.max(0, Math.ceil((deadline.current - Date.now()) / 1000)));
    }, 1000);
    return () => window.clearInterval(id);
  }, [running, done]);

  // The spent span rests the clock — the toggle's fresh start is the
  // writer's own choice, never an automatic restart.
  useEffect(() => {
    if (done) setRunning(false);
  }, [done]);

  const toggle = useCallback(() => {
    if (done) {
      deadline.current = Date.now() + POMODORO_SECONDS * 1000;
      held.current = null;
      setRemaining(POMODORO_SECONDS);
      setRunning(true);
      return;
    }
    if (running) {
      // Pause: hold the exact remainder and freeze the face on it — the
      // last tick may be a fraction of a second behind the clock.
      held.current = Math.max(0, deadline.current - Date.now());
      setRemaining(Math.ceil(held.current / 1000));
      setRunning(false);
    } else {
      // Resume: the held span becomes a fresh deadline from NOW — a sleep
      // while paused spends none of it.
      deadline.current = Date.now() + (held.current ?? POMODORO_SECONDS * 1000);
      held.current = null;
      setRunning(true);
    }
  }, [done, running]);

  const reset = useCallback(() => {
    deadline.current = Date.now() + POMODORO_SECONDS * 1000;
    held.current = null;
    setRemaining(POMODORO_SECONDS);
    setRunning(true);
  }, []);

  return { remaining, running, done, toggle, reset };
}


/** The session word counter's state — the net delta since zen entry. */
export interface SessionWords {
  /** The net words the session added (a removal is honest — negative). */
  words: number;
  /** Feed every edit's whole body; the delta against the last figure rides
   *  the shared whitespace rule (the server's own count). */
  track: (body: string) => void;
}


/**
 * The live session delta: the entry body is the baseline (zero, never a
 * claim), every edit moves the counter by the net words it changed. The
 * hook lives in the zen surface — its lifetime is the spell, so the
 * counter resets on re-entry by construction. The today half of the
 * draft's chip is NOT here: it reads the activity aggregate at the page.
 */
export function useSessionWords(initialBody: string): SessionWords {
  const [words, setWords] = useState(0);
  const previous = useRef(countWords(initialBody));
  const track = useCallback((body: string) => {
    const next = countWords(body);
    const delta = next - previous.current;
    previous.current = next;
    if (delta !== 0) setWords((value) => value + delta);
  }, []);
  return { words, track };
}

// The zen exit's focus return (Task 21's fidelity gate). The desk's Fokus door
// focuses itself when it remounts after the room leaves — a flag the door's ref
// callback takes exactly at mount, not a timer. The columns remount in React's
// async commit, so a rAF poll races it (the door is still null when the frame
// fires, the focus strands on the body) and, retried, spins the event loop under
// load. The flag is deterministic: no race, no overhead. The page sets it only
// when the door is not already mounted; the door clears it by taking it.
// The flag is module state, so it must not outlive the page that set it: both
// exits today remount the door in the commit they leave, but an exit that
// navigates instead would leave it pending — the next mount's door would take
// it and focus itself once, unasked. WorkspacePage's unmount cleanup owns that
// invariant (clearDeskFocus); a fresh page starts with no focus owed.
let deskFocusPending = false;


export function requestDeskFocus(): void {
  deskFocusPending = true;
}


export function takeDeskFocus(): boolean {
  const pending = deskFocusPending;
  deskFocusPending = false;
  return pending;
}


/** The page's unmount clears the pending return — the flag dies with the
 *  page that asked it, never the next mount's door. */
export function clearDeskFocus(): void {
  deskFocusPending = false;
}

// The split's focus handoff. The created scene's editor mounts in the
// selection's commit; a timer or a rAF would race that commit (the door's
// lesson above). The page sets the flag before it selects the new scene and
// the editor instance that mounts takes it exactly once — the same
// deterministic seat the desk's door uses.
let editorFocusPending = false;


export function requestEditorFocus(): void {
  editorFocusPending = true;
}


export function takeEditorFocus(): boolean {
  const pending = editorFocusPending;
  editorFocusPending = false;
  return pending;
}


/** The page's unmount clears the pending seat — the flag dies with the
 *  page that asked it, never the next mount's editor. */
export function clearEditorFocus(): void {
  editorFocusPending = false;
}
