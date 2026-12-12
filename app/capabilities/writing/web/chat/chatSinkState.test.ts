// @vitest-environment jsdom
/**
 * The prose sink's pure state (stage 2, spec sections 8.2/8.7): the captured
 * anchor freezes the live selection inside its scene/epoch/novel identity,
 * and the doors predicate is the enumerated lock — each conjunct flips its
 * door, and the mobile editor's inert never enters it.
 */
import { describe, expect, it } from "vitest";

import { captureAnchor, sinkDoorsEnabled, type SinkDoorsInput } from "./chatSinkState";

const IDENTITY = { sceneId: "scene-1", epoch: "3", novelId: "novel-1" };

const DOORS_OPEN: SinkDoorsInput = {
  hasEditor: true,
  editable: true,
  splitLocked: false,
  zenBusy: false,
  selectionEmpty: false,
};

describe("captureAnchor", () => {
  it("a caret freezes from == to == anchor == head at the caret, inside the identity", () => {
    expect(captureAnchor({ from: 7, to: 7, head: 7, anchor: 7 }, IDENTITY, "insert")).toEqual({
      ...IDENTITY,
      from: 7,
      to: 7,
      anchor: 7,
      head: 7,
    });
  });

  it("a range freezes both ends and its direction, inside the identity", () => {
    // Forward: anchor at from, head at to.
    expect(captureAnchor({ from: 3, to: 9, head: 9, anchor: 3 }, IDENTITY, "replace")).toEqual({
      ...IDENTITY,
      from: 3,
      to: 9,
      anchor: 3,
      head: 9,
    });
    // Backward: anchor at to, head at from — the direction is kept,
    // never flipped to forward.
    expect(captureAnchor({ from: 3, to: 9, head: 3, anchor: 9 }, IDENTITY, "replace")).toEqual({
      ...IDENTITY,
      from: 3,
      to: 9,
      anchor: 9,
      head: 3,
    });
  });
  it("insert over a selection collapses to its head — the caret end, either direction", () => {
    expect(captureAnchor({ from: 3, to: 9, head: 9, anchor: 3 }, IDENTITY, "insert")).toEqual({
      ...IDENTITY,
      from: 9,
      to: 9,
      anchor: 9,
      head: 9,
    });
    expect(captureAnchor({ from: 3, to: 9, head: 3, anchor: 9 }, IDENTITY, "insert")).toEqual({
      ...IDENTITY,
      from: 3,
      to: 3,
      anchor: 3,
      head: 3,
    });
  });

  it("replace over a selection keeps the full range and direction at either head", () => {
    expect(captureAnchor({ from: 3, to: 9, head: 9, anchor: 3 }, IDENTITY, "replace")).toEqual({
      ...IDENTITY,
      from: 3,
      to: 9,
      anchor: 3,
      head: 9,
    });
    expect(captureAnchor({ from: 3, to: 9, head: 3, anchor: 9 }, IDENTITY, "replace")).toEqual({
      ...IDENTITY,
      from: 3,
      to: 9,
      anchor: 9,
      head: 3,
    });
  });});

describe("sinkDoorsEnabled — the enumerated predicate (spec 8.7)", () => {
  it("both doors stand open with a live editable editor and a selection", () => {
    expect(sinkDoorsEnabled(DOORS_OPEN)).toEqual({ canInsert: true, canReplace: true });
  });

  it("an empty caret keeps insert open and closes replace (tile 5)", () => {
    expect(sinkDoorsEnabled({ ...DOORS_OPEN, selectionEmpty: true })).toEqual({
      canInsert: true,
      canReplace: false,
    });
  });

  it("no live editor closes both doors — no target, no door", () => {
    expect(sinkDoorsEnabled({ ...DOORS_OPEN, hasEditor: false })).toEqual({
      canInsert: false,
      canReplace: false,
    });
  });

  it("a non-editable editor closes both doors", () => {
    expect(sinkDoorsEnabled({ ...DOORS_OPEN, editable: false })).toEqual({
      canInsert: false,
      canReplace: false,
    });
  });

  it("an open split panel closes both doors", () => {
    expect(sinkDoorsEnabled({ ...DOORS_OPEN, splitLocked: true })).toEqual({
      canInsert: false,
      canReplace: false,
    });
  });

  it("the zen swap window closes both doors", () => {
    expect(sinkDoorsEnabled({ ...DOORS_OPEN, zenBusy: true })).toEqual({
      canInsert: false,
      canReplace: false,
    });
  });

  it("mobile inert is not consulted: the predicate reads the same with it", () => {
    const inertUnderDrawer: SinkDoorsInput & { inert: boolean } = { ...DOORS_OPEN, inert: true };
    expect(sinkDoorsEnabled(inertUnderDrawer)).toEqual({ canInsert: true, canReplace: true });
    expect(sinkDoorsEnabled({ ...inertUnderDrawer, selectionEmpty: true })).toEqual({
      canInsert: true,
      canReplace: false,
    });
  });
});
