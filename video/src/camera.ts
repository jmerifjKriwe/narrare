import {chapterWindows} from "./timeline";
import type {DemoChapter, DemoFocus} from "./types";

export type Camera = {
  scale: number;
  x: number;
  y: number;
};

const FULL_FRAME: Camera = {scale: 1, x: 0, y: 0};
const CAMERA_EASE_FRAMES = 18;
// Kept in step with scripts/demo_video_manifest.py MAX_CAMERA_SCALE.
export const MAX_CAMERA_SCALE = 1.75;
export const EDGE_SNAP_FRACTION = 0.06;
export const FOCUS_EDGE_PADDING_PX = 48;

const clamp = (value: number, min: number, max: number) =>
  Math.min(max, Math.max(min, value));

const round = (value: number) => Math.round(value * 1000) / 1000;

// Centre the focus, clamp the pan to the page, then snap — today's pan.
// (Not always a snap fixed point: see paddedPan.)
function clampedSnappedCamera(
  focus: DemoFocus,
  width: number,
  height: number,
  scale: number,
): Camera {
  const centerX = focus.x + focus.width / 2;
  const centerY = focus.y + focus.height / 2;
  const maxX = (width * (scale - 1)) / 2;
  const maxY = (height * (scale - 1)) / 2;
  const x = clamp((0.5 - centerX) * width * scale, -maxX, maxX);
  const y = clamp((0.5 - centerY) * height * scale, -maxY, maxY);
  return snapToPageEdges({scale, x, y}, width, height);
}

// Closest pan to today's that keeps this axis's focus edge at least
// FOCUS_EDGE_PADDING_PX inside the frame, the page covering it, and the pan
// a snap fixed point so the production snap after chapterCamera cannot undo
// it. Null when no such pan exists.
function paddedPan(
  start: number,
  size: number,
  dim: number,
  scale: number,
  todayPan: number,
  axis: "x" | "y",
): number | null {
  const half = (dim * (scale - 1)) / 2;
  const lo = Math.max(FOCUS_EDGE_PADDING_PX + half - start * dim * scale, -half);
  const hi = Math.min(dim - FOCUS_EDGE_PADDING_PX + half - (start + size) * dim * scale, half);
  if (lo > hi) return null;

  const candidates: number[] = [];
  if (todayPan >= lo && todayPan <= hi) candidates.push(todayPan);
  if (-half >= lo && -half <= hi) candidates.push(-half);
  if (half >= lo && half <= hi) candidates.push(half);
  const zone = dim * EDGE_SNAP_FRACTION * scale;
  // 0.002 clears the snap-zone boundary past the 0.001 output rounding.
  const middleLo = Math.max(lo, -half + zone + 0.002);
  const middleHi = Math.min(hi, half - zone - 0.002);
  if (middleLo <= middleHi) candidates.push(clamp(todayPan, middleLo, middleHi));

  // Flush and today pans are not always snap fixed points: where the snap
  // zones overlap snap flips one flush to the other, and float error at
  // exact flush can do the same. Validate each rounded candidate against
  // the real snap (its axes are independent, so a per-axis probe works)
  // and keep the closest that survives, still inside [lo, hi].
  let best: number | null = null;
  for (const candidate of candidates) {
    const rounded = round(candidate);
    // Candidates are generated inside [lo, hi] and rounded to the 0.001
    // output grid, so a rounded candidate sits at most half a grid step
    // (0.0005) outside; 0.0006 covers that plus float error in the bounds
    // (e.g. half=432 is 431.99999999999994 as a float).
    if (rounded < lo - 0.0006 || rounded > hi + 0.0006) continue;
    const snapped = snapToPageEdges(
      axis === "x" ? {scale, x: rounded, y: 0} : {scale, x: 0, y: rounded},
      dim,
      dim,
    );
    if ((axis === "x" ? snapped.x : snapped.y) !== rounded) continue;
    if (best === null || Math.abs(rounded - todayPan) < Math.abs(best - todayPan)) {
      best = rounded;
    }
  }
  return best;
}

function paddedCamera(focus: DemoFocus, width: number, height: number, scale: number): Camera | null {
  const today = clampedSnappedCamera(focus, width, height, scale);
  const x = paddedPan(focus.x, focus.width, width, scale, today.x, "x");
  if (x === null) return null;
  const y = paddedPan(focus.y, focus.height, height, scale, today.y, "y");
  if (y === null) return null;
  return {scale, x, y};
}

// Rendering asks for the same chapter target on every frame, and the
// lowering search is the expensive part, so memoize by focus values.
// Bounded well above one render's chapter count; cleared when full.
const TARGET_CACHE_LIMIT = 512;
const targetCache = new Map<string, Camera>();

function targetFor(focus: DemoFocus | null, width: number, height: number, zoom = 1): Camera {
  if (focus === null) return FULL_FRAME;
  const key = `${focus.x}|${focus.y}|${focus.width}|${focus.height}|${zoom}|${width}|${height}`;
  const cached = targetCache.get(key);
  if (cached !== undefined) return {...cached};
  const result = computeTargetFor(focus, width, height, zoom);
  if (targetCache.size >= TARGET_CACHE_LIMIT) targetCache.clear();
  targetCache.set(key, {...result});
  return {...result};
}

function computeTargetFor(focus: DemoFocus, width: number, height: number, zoom: number): Camera {
  const widthScale = (1.45 * 0.4) / focus.width;
  const heightScale = Math.max(1.2, 0.92 / focus.height);
  const base = clamp(Math.min(widthScale, heightScale), 1, MAX_CAMERA_SCALE);
  const chosenScale = round(clamp(base * zoom, 1, MAX_CAMERA_SCALE));
  // A block that does not fit at the chosen scale keeps today's framing and
  // is never lowered. A fitting block that no snap-fixed pan can place inside
  // the padding at the chosen scale is lowered in 0.001 steps (the output
  // rounding grid), keeping the first scale that works; if none does — the
  // block's page-edge gap makes 48px unreachable within page-cover — today's
  // framing stands unchanged.
  const fits =
    focus.width * width * chosenScale <= width - 2 * FOCUS_EDGE_PADDING_PX &&
    focus.height * height * chosenScale <= height - 2 * FOCUS_EDGE_PADDING_PX;
  if (!fits) return clampedSnappedCamera(focus, width, height, chosenScale);

  const padded = paddedCamera(focus, width, height, chosenScale);
  if (padded !== null) return padded;
  for (let scale = round(chosenScale - 0.001); scale >= 1; scale = round(scale - 0.001)) {
    const lowered = paddedCamera(focus, width, height, scale);
    if (lowered !== null) return lowered;
  }
  return clampedSnappedCamera(focus, width, height, chosenScale);
}

export function chapterCamera(
  chapter: DemoChapter,
  previous: DemoChapter | null,
  localFrame: number,
  width: number,
  height: number,
): Camera {
  const target = targetFor(chapter.focus, width, height, chapter.zoom ?? 1);
  if (chapter.camera === "cut") {
    // A navigation happened between the chapters: the old page must not ease in.
    return {scale: round(target.scale), x: round(target.x), y: round(target.y)};
  }
  const from =
    previous === null ? FULL_FRAME : targetFor(previous.focus, width, height, previous.zoom ?? 1);
  const progress = clamp(localFrame / CAMERA_EASE_FRAMES, 0, 1);
  const eased = 1 - (1 - progress) ** 3;

  return {
    scale: round(from.scale + (target.scale - from.scale) * eased),
    x: round(from.x + (target.x - from.x) * eased),
    y: round(from.y + (target.y - from.y) * eased),
  };
}

export function snapToPageEdges(camera: Camera, width: number, height: number): Camera {
  const {scale} = camera;
  if (scale <= 1) return camera;

  // The page layer scales around its centre, so the visible region of the page is
  // offset from the viewport by (half the scaled overflow - the pan) / scale.
  // Flush means the page's own edge sits exactly on the viewport edge:
  // x = +width*(scale-1)/2 for the left, -that for the right (and likewise y).
  const halfX = (width * (scale - 1)) / 2;
  const halfY = (height * (scale - 1)) / 2;
  const left = (halfX - camera.x) / scale;
  const right = left + width / scale;
  const top = (halfY - camera.y) / scale;
  const bottom = top + height / scale;
  let {x, y} = camera;

  if (left >= 0 && left <= width * EDGE_SNAP_FRACTION) {
    x = halfX;
  } else if (right <= width && width - right <= width * EDGE_SNAP_FRACTION) {
    x = -halfX;
  }
  if (top >= 0 && top <= height * EDGE_SNAP_FRACTION) {
    y = halfY;
  } else if (bottom <= height && height - bottom <= height * EDGE_SNAP_FRACTION) {
    y = -halfY;
  }
  return {scale, x: round(x), y: round(y)};
}

export function cameraForFrame(
  chapters: DemoChapter[],
  frame: number,
  width: number,
  height: number,
): Camera {
  if (chapters.length === 0) return FULL_FRAME;
  const windows = chapterWindows({chapters});
  let index = 0;
  for (let candidate = windows.length - 1; candidate >= 0; candidate -= 1) {
    const candidateWindow = windows[candidate];
    if (candidateWindow === undefined) {
      throw new Error(`Missing chapter window at index ${candidate}`);
    }
    if (frame >= candidateWindow.from) {
      index = candidate;
      break;
    }
  }
  const chapter = chapters[index];
  if (chapter === undefined) {
    throw new Error(`Missing chapter at index ${index}`);
  }
  const currentWindow = windows[index];
  if (currentWindow === undefined) {
    throw new Error(`Missing chapter window at index ${index}`);
  }
  let previous: DemoChapter | null = null;
  if (index !== 0) {
    const previousChapter = chapters[index - 1];
    if (previousChapter === undefined) {
      throw new Error(`Missing chapter at index ${index - 1}`);
    }
    previous = previousChapter;
  }
  return chapterCamera(chapter, previous, frame - currentWindow.from, width, height);
}
