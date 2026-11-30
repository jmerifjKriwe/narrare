import type {Camera} from "./camera";
import type {DemoFocus} from "./types";

export type Corner = "bottom-left" | "bottom-right" | "top-right" | "top-left";

export type Rect = {left: number; top: number; width: number; height: number};

export const CAPTION_MARGIN = 40;
export const CAPTION_MAX_WIDTH = 600;
export const KEEP_CLEAR_PADDING = 16;

/** The box's estimated height: a fixed header plus 42 px per 26-character line. */
export function estimateCaptionHeight(caption: string): number {
  return 116 + 42 * Math.max(1, Math.ceil(caption.length / 26));
}

/** Where a page focus lands on screen under the centre-origin camera. */
export function keepClearScreenRect(
  keepClear: DemoFocus,
  camera: Camera,
  width: number,
  height: number,
): Rect {
  return {
    left: width / 2 + (keepClear.x * width - width / 2) * camera.scale + camera.x,
    top: height / 2 + (keepClear.y * height - height / 2) * camera.scale + camera.y,
    width: keepClear.width * width * camera.scale,
    height: keepClear.height * height * camera.scale,
  };
}

const intersects = (a: Rect, b: Rect): boolean =>
  a.left < b.left + b.width &&
  a.left + a.width > b.left &&
  a.top < b.top + b.height &&
  a.top + a.height > b.top;

export function captionCorner(
  keepClear: DemoFocus | null,
  camera: Camera,
  caption: string,
  width: number,
  height: number,
): Corner {
  if (keepClear === null) return "bottom-left";

  const subject = keepClearScreenRect(keepClear, camera, width, height);
  const grown = {
    left: subject.left - KEEP_CLEAR_PADDING,
    top: subject.top - KEEP_CLEAR_PADDING,
    width: subject.width + 2 * KEEP_CLEAR_PADDING,
    height: subject.height + 2 * KEEP_CLEAR_PADDING,
  };
  const boxHeight = estimateCaptionHeight(caption);
  const boxWidth = Math.min(CAPTION_MAX_WIDTH, width - 2 * CAPTION_MARGIN);
  const right = width - CAPTION_MARGIN - boxWidth;
  const top = height - CAPTION_MARGIN - boxHeight;

  const corners: Array<[Corner, Rect]> = [
    ["bottom-left", {left: CAPTION_MARGIN, top, width: boxWidth, height: boxHeight}],
    ["bottom-right", {left: right, top, width: boxWidth, height: boxHeight}],
    ["top-right", {left: right, top: CAPTION_MARGIN, width: boxWidth, height: boxHeight}],
    ["top-left", {left: CAPTION_MARGIN, top: CAPTION_MARGIN, width: boxWidth, height: boxHeight}],
  ];
  for (const [corner, box] of corners) {
    if (!intersects(box, grown)) return corner;
  }
  // The design's fallback: when the subject leaves no clear corner, stay put.
  return "bottom-left";
}

export function captionInset(corner: Corner): {
  left?: number;
  top?: number;
  right?: number;
  bottom?: number;
} {
  switch (corner) {
    case "bottom-left":
      return {left: CAPTION_MARGIN, bottom: CAPTION_MARGIN};
    case "bottom-right":
      return {right: CAPTION_MARGIN, bottom: CAPTION_MARGIN};
    case "top-right":
      return {right: CAPTION_MARGIN, top: CAPTION_MARGIN};
    case "top-left":
      return {left: CAPTION_MARGIN, top: CAPTION_MARGIN};
  }
}
