import {describe, expect, it} from "vitest";

import {
  CAPTION_MARGIN,
  CAPTION_MAX_WIDTH,
  captionCorner,
  captionInset,
  estimateCaptionHeight,
  KEEP_CLEAR_PADDING,
  keepClearScreenRect,
} from "./placement";

describe("estimateCaptionHeight", () => {
  it("counts lines of 26 characters, with a fixed header", () => {
    expect(estimateCaptionHeight("")).toBe(158);
    expect(estimateCaptionHeight("x".repeat(26))).toBe(158);
    expect(estimateCaptionHeight("x".repeat(27))).toBe(200);
  });
});

describe("keepClearScreenRect", () => {
  it("maps the page focus through the centre-origin camera", () => {
    expect(
      keepClearScreenRect({x: 0.5, y: 0.5, width: 0.2, height: 0.2}, {scale: 1.5, x: 0, y: 0}, 1920, 1080),
    ).toEqual({left: 960, top: 540, width: 576, height: 324});
  });

  it("follows the pan and the scale", () => {
    expect(
      keepClearScreenRect({x: 0, y: 0, width: 0.2, height: 0.2}, {scale: 1.5, x: -100, y: -50}, 1920, 1080),
    ).toEqual({left: -580, top: -320, width: 576, height: 324});
  });
});

describe("captionCorner", () => {
  it("sends a caption away from a subject in the lower left", () => {
    expect(
      captionCorner(
        {x: 0.1, y: 0.6, width: 0.3, height: 0.3},
        {scale: 1, x: 0, y: 0},
        "c".repeat(60),
        1920,
        1080,
      ),
    ).toBe("bottom-right");
  });

  it("keeps the lower left with no subject or one that fills the frame", () => {
    expect(captionCorner(null, {scale: 1, x: 0, y: 0}, "c", 1920, 1080)).toBe("bottom-left");
    expect(
      captionCorner({x: 0, y: 0, width: 1, height: 1}, {scale: 1, x: 0, y: 0}, "c", 1920, 1080),
    ).toBe("bottom-left");
  });

  it("counts the keep-clear padding, not just the raw rectangle", () => {
    // The subject's left edge is 8 px to the right of the caption's right edge,
    // so the raw rectangle clears it; the 16 px growth must send the caption right.
    const subject = {x: 648 / 1920, y: 0.7, width: 0.2, height: 0.2};
    expect(
      captionCorner(subject, {scale: 1, x: 0, y: 0}, "c".repeat(60), 1920, 1080),
    ).toBe("bottom-right");
  });

  it("moves above the subject when the whole bottom half is blocked", () => {
    expect(
      captionCorner({x: 0, y: 0.55, width: 1, height: 0.45}, {scale: 1, x: 0, y: 0}, "c".repeat(60), 1920, 1080),
    ).toBe("top-right");
  });

  it("uses the constants the layout renders", () => {
    expect(CAPTION_MARGIN).toBe(40);
    expect(CAPTION_MAX_WIDTH).toBe(600);
    expect(KEEP_CLEAR_PADDING).toBe(16);
  });
});

describe("captionInset", () => {
  it("pins each corner with the shared margin", () => {
    expect(captionInset("bottom-left")).toEqual({left: 40, bottom: 40});
    expect(captionInset("bottom-right")).toEqual({right: 40, bottom: 40});
    expect(captionInset("top-right")).toEqual({right: 40, top: 40});
    expect(captionInset("top-left")).toEqual({left: 40, top: 40});
  });
});
