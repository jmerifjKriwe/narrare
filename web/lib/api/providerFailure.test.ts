import { describe, expect, it } from "vitest";

import { locales } from "../generated/catalogs";
import { catalogText, merged } from "../test/catalogs";
import { providerFailure } from "./providerFailure";

const KEY_STORE_REMEDY =
  "the API key has nowhere to be stored yet: no OS keychain is available and" +
  " NARRE_SECRET_KEY is not set — set NARRE_SECRET_KEY, or make a keychain" +
  " available, and probe again";

describe("the bounded provider failure vocabulary", () => {
  it.each([
    ["the provider call timed out", "errors.providerTimeout", undefined],
    [
      "the provider call timed out (time budget exceeded)",
      "errors.providerTimeout",
      undefined,
    ],
    [
      "the provider stream ended before its completion marker",
      "errors.providerStreamError",
      undefined,
    ],
    ["the provider could not be reached", "errors.providerUnreachable", undefined],
    ["the provider call failed", "errors.providerFailed", undefined],
    ["the endpoint refused the credential (401)", "errors.providerCredentialRefused", undefined],
    ["model discovery failed", "errors.modelDiscoveryFailed", undefined],
    ["the provider answered malformed stream data", "errors.providerMalformedStream", undefined],
    ["the stream carried an error event", "errors.providerStreamError", undefined],
    ["the embedding endpoint could not be reached", "errors.embeddingUnreachable", undefined],
    ["the embedding endpoint answered invalid JSON", "errors.embeddingInvalidJson", undefined],
    [
      "the embedding endpoint answered an unexpected shape",
      "errors.embeddingWrongShape",
      undefined,
    ],
    ["the embedding model could not be probed", "errors.embeddingModelProbeFailed", undefined],
    ["the embedding endpoint failed the probe", "errors.embeddingProbeFailed", undefined],
    ["the embedding call failed", "errors.embeddingCallFailed", undefined],
    ["embedding-not-configured", "errors.embeddingNotConfigured", undefined],
    ["ai-disabled", "errors.aiDisabled", undefined],
    [
      "provider kind 'fake' is a development tool; set NARRE_ALLOW_FAKE=1 to use it",
      "errors.providerFakeDisabled",
      undefined,
    ],
    [KEY_STORE_REMEDY, "errors.keyStoreRemedy", undefined],
  ])("maps %s to %s", (sentence, key, params) => {
    expect(providerFailure(sentence)).toEqual(params === undefined ? { key } : { key, params });
  });

  it.each([
    [
      "the endpoint does not serve the model 'glm-5.3'",
      "errors.providerModelNotFound",
      { model: "'glm-5.3'" },
    ],
    ["the endpoint answered 503", "errors.providerAnswered", { status: "503" }],
    [
      "a half-configured openai-chat provider is refused; missing or unusable: base_url",
      "errors.endpointMisconfigured",
      { field: "base_url" },
    ],
    [
      "a openai-chat provider at a non-local endpoint refuses http://: plain http is cleartext",
      "errors.endpointCleartext",
      undefined,
    ],
    [
      "a half-configured embedding endpoint is refused; missing or unusable: api_key",
      "errors.endpointMisconfigured",
      { field: "api_key" },
    ],
    [
      "an embedding endpoint at a non-local endpoint refuses http://: plain http is cleartext",
      "errors.endpointCleartext",
      undefined,
    ],
    ["the embedding endpoint answered 429", "errors.embeddingAnswered", { status: "429" }],
    [
      "the embedding vendor returned 2 vectors for 3 texts",
      "errors.embeddingVectorCount",
      { vectors: 2, texts: 3 },
    ],
    ["the embedding vendor answered 2 widths", "errors.embeddingWidths", { widths: 2 }],
    [
      "a profile of kind 'fake' serves nothing; create an endpoint profile or activate a catalog entry",
      "errors.embeddingProfileKind",
      { kind: "fake" },
    ],
    [
      "the catalog carries no entry named nope",
      "errors.embeddingEntryUnknown",
      { entry: "nope" },
    ],
    [
      "entry unpinned-test is not pinned; NARRE_EMBEDDING_CATALOG names an unpinned row",
      "errors.embeddingEntryUnpinned",
      { entry: "unpinned-test" },
    ],
    [
      "model 'embeddinggemma-300m' is not in the catalog; create a profile for a listed entry",
      "errors.embeddingModelNotInCatalog",
      { model: "embeddinggemma-300m" },
    ],
    [
      "model_revision '0000' does not match the catalog's pinned sha256 abc for model.onnx; the profile is a snapshot — create a new one for the entry's current file",
      "errors.embeddingRevisionMismatch",
      undefined,
    ],
    [
      "model.onnx is missing under /models/embeddinggemma-300m",
      "errors.embeddingModelFiles",
      undefined,
    ],
    [
      "the keychain no longer holds the key stored under 0f8fad5b-d9cb-469f-a165-70867728950e",
      "errors.keyUnavailable",
      undefined,
    ],
    [
      "cannot decrypt the key stored under 0f8fad5b-d9cb-469f-a165-70867728950e: NARRE_SECRET_KEY is not set",
      "errors.keyUnavailable",
      undefined,
    ],
  ])("maps %s to %s with its safe facts", (sentence, key, params) => {
    expect(providerFailure(sentence)).toEqual(params === undefined ? { key } : { key, params });
  });

  it("maps null, empty and foreign text to the safe generic fallback", () => {
    for (const foreign of [
      null,
      undefined,
      "",
      "401 vom Endpunkt",
      "sk-SENTINEL-KEY-18 SENTINEL-PROSE-18",
      "the provider call timed out sk-SENTINEL-KEY-18 SENTINEL-PROSE-18",
    ]) {
      expect(providerFailure(foreign)).toEqual({ key: "errors.connectionTestFailed" });
    }
  });

  it("names a sentence in every catalog for every mapped category", () => {
    const keys = [
      "errors.connectionTestFailed",
      "errors.embeddingAnswered",
      "errors.embeddingCallFailed",
      "errors.embeddingEntryUnknown",
      "errors.embeddingEntryUnpinned",
      "errors.embeddingInvalidJson",
      "errors.embeddingModelFiles",
      "errors.embeddingModelNotInCatalog",
      "errors.embeddingModelProbeFailed",
      "errors.embeddingProfileKind",
      "errors.embeddingProbeFailed",
      "errors.embeddingRevisionMismatch",
      "errors.embeddingUnreachable",
      "errors.embeddingVectorCount",
      "errors.embeddingWidths",
      "errors.embeddingWrongShape",
      "errors.endpointCleartext",
      "errors.endpointMisconfigured",
      "errors.keyStoreRemedy",
      "errors.modelDiscoveryFailed",
      "errors.providerAnswered",
      "errors.providerCredentialRefused",
      "errors.providerFakeDisabled",
      "errors.providerMalformedStream",
      "errors.providerModelNotFound",
      "errors.providerStreamError",
      "errors.providerTimeout",
      "errors.providerUnreachable",
    ] as const;
    for (const language of locales) {
      for (const key of keys) expect(catalogText(merged[language], key)).toMatch(/\S/);
    }
  });
});
