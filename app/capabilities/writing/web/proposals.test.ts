// @vitest-environment node
/**
 * proposalErrorKey (2.2 M2): the wire codes land on their own sentences —
 * ai-disabled and key-unavailable speak through the shared errors catalog
 * (the CODE_KEY faces), never the "add a provider" not-configured copy.
 */
import { describe, expect, it } from "vitest";

import { ApiError } from "@shell/lib/api/errors";

import { proposalErrorKey } from "./proposals";

function coded(code: string, status = 409) {
  return new ApiError("refused", { status, code });
}

describe("proposalErrorKey — the wire codes' own sentences", () => {
  it("ai-disabled speaks the shared aiDisabled face, not not-configured", () => {
    expect(proposalErrorKey(coded("ai-disabled"))).toBe("errors.aiDisabled");
  });

  it("key-unavailable speaks the shared keyUnavailable face", () => {
    expect(proposalErrorKey(coded("key-unavailable"))).toBe("errors.keyUnavailable");
  });

  it("llm-not-configured keeps the proposals not-configured sentence", () => {
    expect(proposalErrorKey(coded("llm-not-configured"))).toBe(
      "writing.workspace.proposals.errorNotConfigured",
    );
  });

  it("the neighbouring codes keep their proposals faces", () => {
    expect(proposalErrorKey(coded("provider-error", 502))).toBe(
      "writing.workspace.proposals.errorProvider",
    );
    expect(proposalErrorKey(coded("scene_conflict"))).toBe(
      "writing.workspace.proposals.errorSceneConflict",
    );
    expect(proposalErrorKey(new ApiError("refused", { status: 409 }))).toBe(
      "writing.workspace.proposals.errorSelection",
    );
  });
});
