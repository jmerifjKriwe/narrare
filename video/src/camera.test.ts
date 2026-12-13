import {describe, expect, it} from "vitest";

import {
  chapterCamera,
  cameraForFrame,
  EDGE_SNAP_FRACTION,
  FOCUS_EDGE_PADDING_PX,
  snapToPageEdges,
  type Camera,
} from "./camera";
import {captionOpacity} from "./caption";
import type {DemoChapter, DemoFocus} from "./types";

const graph: DemoChapter = {
  id: "graph",
  title: "Graph",
  caption: "The canon is ready.",
  focus: null,
  keepClear: null,
  camera: "ease",
  localStartFrame: 0,
  liveFrames: 60,
  holdFrames: 0,
  gapFrames: 0,
  durationFrames: 60,
};
const interview: DemoChapter = {
  id: "interview",
  title: "Interview",
  caption: "Answer the questions.",
  focus: {x: 0.72, y: 0.1, width: 0.24, height: 0.8},
  keepClear: null,
  camera: "ease",
  localStartFrame: 60,
  liveFrames: 120,
  holdFrames: 0,
  gapFrames: 0,
  durationFrames: 120,
};

describe("captionOpacity", () => {
  it("fades a short chapter in and out without reversing the timeline", () => {
    expect(captionOpacity(0, 5)).toBe(0);
    expect(captionOpacity(2, 5)).toBe(1);
    expect(captionOpacity(4, 5)).toBe(0);
    expect(captionOpacity(5, 5)).toBe(0);
  });
});

describe("cameraForFrame", () => {
  it("keeps the full recording in frame when a chapter has no focus", () => {
    expect(cameraForFrame([graph], 0, 1920, 1080)).toEqual({scale: 1, x: 0, y: 0});
  });

  it("eases a focused first chapter from the full frame, never cuts into it", () => {
    const first: DemoChapter = {
      ...interview,
      localStartFrame: 0,
      focus: {x: 0.703125, y: 0.044444, width: 0.296875, height: 0.911112},
    };

    expect(cameraForFrame([first], 0, 1920, 1080)).toEqual({scale: 1, x: 0, y: 0});
    expect(cameraForFrame([first], 18, 1920, 1080)).toEqual({scale: 1.2, x: -192, y: 0});
  });

  it("zooms a real full-height side panel and clamps its horizontal pan", () => {
    const panel: DemoChapter = {
      ...interview,
      localStartFrame: 0,
      focus: {x: 0.703125, y: 0.044444, width: 0.296875, height: 0.911112},
    };

    expect(cameraForFrame([panel], 18, 1920, 1080)).toEqual({
      scale: 1.2,
      x: -192,
      y: 0,
    });
  });

  // Padding exception: at scale 1.75 this block fits by size, but its right
  // edge is 19.2 page px from the page edge, so within page-cover its right
  // margin is 33.6 on-screen px at best — 48px is unreachable at any scale
  // ≤ 1.75 (lowering only shrinks the gap). Kept unchanged per that ruling.
  it("pans vertically toward a deliberate dossier relation sub-region", () => {
    const relations: DemoChapter = {
      ...interview,
      localStartFrame: 0,
      focus: {x: 0.73, y: 0.55, width: 0.26, height: 0.12},
    };

    expect(cameraForFrame([relations], 18, 1920, 1080)).toEqual({
      scale: 1.75,
      x: -720,
      y: -207.9,
    });
  });

  it("eases from the wide shot into the next chapter", () => {
    const camera = cameraForFrame([graph, interview], 69, 1920, 1080);
    expect(camera.scale).toBeCloseTo(1.175);
    expect(camera.x).toBeCloseTo(-168);
    expect(camera.y).toBeCloseTo(0);
  });

  it("holds the full frame for a chapter's ease delay before moving", () => {
    const delayed: DemoChapter = {
      ...interview,
      localStartFrame: 0,
      easeDelayFrames: 45,
    };

    expect(cameraForFrame([delayed], 0, 1920, 1080)).toEqual({scale: 1, x: 0, y: 0});
    expect(cameraForFrame([delayed], 44, 1920, 1080)).toEqual({scale: 1, x: 0, y: 0});
    expect(cameraForFrame([delayed], 45, 1920, 1080)).toEqual({scale: 1, x: 0, y: 0});
    expect(cameraForFrame([delayed], 63, 1920, 1080)).toEqual({scale: 1.2, x: -192, y: 0});
    expect(cameraForFrame([delayed], 100, 1920, 1080)).toEqual(
      cameraForFrame([delayed], 63, 1920, 1080),
    );
  });

  it("lands the real first-start welcome focus at the moderated 1.2x scale", () => {
    const welcome: DemoChapter = {
      ...graph,
      // The two door cards' union on the 1280x720 welcome capture.
      focus: {x: 32 / 1280, y: 460 / 720, width: 824 / 1280, height: 260 / 720},
      zoom: 1.2,
      easeDelayFrames: 57,
      liveFrames: 120,
      durationFrames: 120,
    };

    expect(cameraForFrame([welcome], 57, 1920, 1080)).toEqual({scale: 1, x: 0, y: 0});
    const settled = cameraForFrame([welcome], 57 + 18, 1920, 1080);
    expect(settled.scale).toBeCloseTo(1.2);
    expect(settled.scale).toBeLessThanOrEqual(1.3);
  });

  it("reaches the target by the pre-roll and stays still through a hold", () => {
    const held: DemoChapter = {
      ...interview,
      localStartFrame: 0,
      liveFrames: 60,
      holdFrames: 74,
      durationFrames: 134,
    };
    const settled = cameraForFrame([held], 18, 1920, 1080);

    expect(cameraForFrame([held], 59, 1920, 1080)).toEqual(settled);
    expect(cameraForFrame([held], 60, 1920, 1080)).toEqual(settled);
    expect(cameraForFrame([held], 133, 1920, 1080)).toEqual(settled);
  });

  it("centers an off-axis focus and clamps the pan at the frame edge", () => {
    const chapter: DemoChapter = {
      ...interview,
      localStartFrame: 0,
      focus: {x: 0.1, y: 0.1, width: 0.4, height: 0.4},
    };
    expect(cameraForFrame([chapter], 18, 1920, 1080)).toEqual({
      scale: 1.45,
      x: 432,
      y: 243,
    });
  });
});

describe("chapterCamera cut", () => {
  // Same unreachable-padding case as the relations test above (33.6px < 48px).
  const relations: DemoChapter = {
    ...interview,
    localStartFrame: 0,
    camera: "cut",
    focus: {x: 0.73, y: 0.55, width: 0.26, height: 0.12},
  };

  it("starts a chapter that cuts on its target, without an ease from the old page", () => {
    expect(chapterCamera(relations, graph, 0, 1920, 1080)).toEqual({
      scale: 1.75,
      x: -720,
      y: -207.9,
    });
    expect(chapterCamera(relations, graph, 0, 1920, 1080)).toEqual(
      chapterCamera(relations, graph, 18, 1920, 1080),
    );
  });

  it("keeps easing the first frame of an in-page transition", () => {
    const eased = {...relations, camera: "ease" as const};
    expect(chapterCamera(eased, graph, 0, 1920, 1080)).toEqual({scale: 1, x: 0, y: 0});
  });
});

describe("snapToPageEdges", () => {
  it("uses the design's six percent threshold", () => {
    expect(EDGE_SNAP_FRACTION).toBe(0.06);
  });

  it("pulls a sliver of the page's left and top edges flush", () => {
    // Centre origin: at scale 1.2 a visible region from x 16.7 / y 25 means the
    // page edges sit just inside the viewport. Flush is x = +width*(scale-1)/2.
    expect(snapToPageEdges({scale: 1.2, x: 172, y: 78}, 1920, 1080)).toEqual({
      scale: 1.2,
      x: 192,
      y: 108,
    });
  });

  it("pulls a sliver of the page's right and bottom edges flush", () => {
    expect(snapToPageEdges({scale: 1.2, x: -172, y: -78}, 1920, 1080)).toEqual({
      scale: 1.2,
      x: -192,
      y: -108,
    });
  });

  it("leaves margins wider than the threshold alone", () => {
    // 176.7 px and 90 px of margin are both above 6 % (115.2 px, 64.8 px).
    expect(snapToPageEdges({scale: 1.2, x: -20, y: 0}, 1920, 1080)).toEqual({
      scale: 1.2,
      x: -20,
      y: 0,
    });
  });

  it("never moves the full frame", () => {
    expect(snapToPageEdges({scale: 1, x: 0, y: 0}, 1920, 1080)).toEqual({scale: 1, x: 0, y: 0});
  });
});

describe("a package-local zoom", () => {
  it("multiplies a wide focus's full-frame scale and clamps the pan to the page", () => {
    const strip: DemoChapter = {
      ...graph,
      focus: {x: 0.075, y: 0.1598, width: 0.9, height: 0.3054},
      zoom: 1.23,
    };

    expect(chapterCamera(strip, null, 18, 1920, 1080)).toEqual({
      scale: 1.23,
      x: -59.04,
      y: 124.2,
    });
  });

  it("never passes the renderer's 1.75 clamp", () => {
    const tight: DemoChapter = {
      ...graph,
      focus: {x: 0.05, y: 0.1, width: 0.2, height: 0.2},
      zoom: 1.75,
    };

    expect(chapterCamera(tight, null, 18, 1920, 1080).scale).toBe(1.75);
  });
});

describe("focus edge padding, reachable within page-cover", () => {
  it("uses the design's 48px padding", () => {
    expect(FOCUS_EDGE_PADDING_PX).toBe(48);
  });

  function onScreenMargins(focus: DemoFocus, camera: Camera, width: number, height: number) {
    const halfX = (width * (camera.scale - 1)) / 2;
    const halfY = (height * (camera.scale - 1)) / 2;
    const left = focus.x * width * camera.scale + camera.x - halfX;
    const top = focus.y * height * camera.scale + camera.y - halfY;
    const right = width - ((focus.x + focus.width) * width * camera.scale + camera.x - halfX);
    const bottom =
      height - ((focus.y + focus.height) * height * camera.scale + camera.y - halfY);
    return {left, top, right, bottom};
  }

  it("keeps a fitting block reachable within page-cover at least 48px from every edge after snap", () => {
    const block: DemoChapter = {
      ...interview,
      localStartFrame: 0,
      focus: {x: 0.05, y: 0.05, width: 0.2, height: 0.5},
    };

    // Production composition (DemoVideo ChapterScene): snap after chapterCamera.
    // The raw settled value itself must be a snap fixed point, so that snap
    // cannot undo the padding.
    const raw = chapterCamera(block, null, 18, 1920, 1080);
    const settled = snapToPageEdges(raw, 1920, 1080);
    const margins = onScreenMargins(block.focus!, settled, 1920, 1080);

    expect(snapToPageEdges(raw, 1920, 1080)).toEqual(raw);
    expect(margins.left).toBeGreaterThanOrEqual(FOCUS_EDGE_PADDING_PX);
    expect(margins.top).toBeGreaterThanOrEqual(FOCUS_EDGE_PADDING_PX);
    expect(margins.right).toBeGreaterThanOrEqual(FOCUS_EDGE_PADDING_PX);
    expect(margins.bottom).toBeGreaterThanOrEqual(FOCUS_EDGE_PADDING_PX);
    // No snap-fixed padded pan exists at the chosen 1.75, so lowering happened.
    expect(raw.scale).toBeLessThan(1.75);
  });

  it("rejects flush pans that snap flips at overlapping-snap-zone scales", () => {
    // Chosen scale 1.055: the snap zones overlap (scale ≤ 1/(1-0.06)), so
    // neither flush pan is a snap fixed point — snap flips +half to -half.
    // The padding search must therefore keep lowering until it stops at the
    // first scale whose candidate pan is a snap fixed point under the real snap.
    const block: DemoChapter = {
      ...interview,
      localStartFrame: 0,
      focus: {x: 0.05, y: 0.05, width: 0.55, height: 0.05},
    };

    const raw = chapterCamera(block, null, 18, 1920, 1080);
    const settled = snapToPageEdges(raw, 1920, 1080);
    const margins = onScreenMargins(block.focus!, settled, 1920, 1080);

    expect(snapToPageEdges(raw, 1920, 1080)).toEqual(raw);
    expect(margins.left).toBeGreaterThanOrEqual(FOCUS_EDGE_PADDING_PX);
    expect(margins.top).toBeGreaterThanOrEqual(FOCUS_EDGE_PADDING_PX);
    expect(margins.right).toBeGreaterThanOrEqual(FOCUS_EDGE_PADDING_PX);
    expect(margins.bottom).toBeGreaterThanOrEqual(FOCUS_EDGE_PADDING_PX);
    expect(raw.scale).toBeLessThan(1.055);
  });

  it("returns equal targets for repeated calls and keeps different focuses apart", () => {
    const block: DemoChapter = {
      ...interview,
      localStartFrame: 0,
      focus: {x: 0.05, y: 0.05, width: 0.2, height: 0.5},
    };
    const other: DemoChapter = {
      ...block,
      focus: {x: 0.4, y: 0.3, width: 0.2, height: 0.2},
    };

    const first = chapterCamera(block, null, 18, 1920, 1080);
    expect(chapterCamera(block, null, 18, 1920, 1080)).toEqual(first);
    expect(chapterCamera(other, null, 18, 1920, 1080)).not.toEqual(first);
  });
});
