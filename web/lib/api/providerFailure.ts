/**
 * The bounded provider/embedding failure vocabulary at the display boundary.
 *
 * The kernel's probe and test doors carry a safe, authored English sentence
 * (finding 18's SafeError / SafeRuntimeError set), not raw provider or SDK
 * text. The wire's probe/test results have one free-text `error` field, so
 * the face maps those finite authored sentences to catalog keys here instead
 * of rendering the English sentence in a translated UI (standing rule 5).
 * Dynamic facts the kernel authored ride as localized message parameters —
 * status codes, model names, counts, field names — so the diagnosis stays
 * useful without showing the raw sentence. Anything outside the mapping,
 * including foreign text, chooses the safe generic fallback and is never
 * rendered verbatim.
 */
import { useCallback } from "react";

import { useTranslation, type MessageKey } from "../i18n";

export interface ProviderFailureMessage {
  key: MessageKey;
  params?: Record<string, string | number>;
}

const FALLBACK: ProviderFailureMessage = { key: "errors.connectionTestFailed" };

/** The probe store remedy the kernel's secrets module shares between both probe doors. */
const KEY_STORE_REMEDY =
  "the API key has nowhere to be stored yet: no OS keychain is available and" +
  " NARRE_SECRET_KEY is not set — set NARRE_SECRET_KEY, or make a keychain" +
  " available, and probe again";

const EXACT: Readonly<Record<string, MessageKey>> = {
  "the provider call timed out": "errors.providerTimeout",
  "the provider call timed out (time budget exceeded)": "errors.providerTimeout",
  "the provider stream ended before its completion marker": "errors.providerStreamError",
  "the provider could not be reached": "errors.providerUnreachable",
  "the provider call failed": "errors.providerFailed",
  "the endpoint refused the credential (401)": "errors.providerCredentialRefused",
  "model discovery failed": "errors.modelDiscoveryFailed",
  "the provider answered malformed stream data": "errors.providerMalformedStream",
  "the stream carried an error event": "errors.providerStreamError",
  "the embedding endpoint could not be reached": "errors.embeddingUnreachable",
  "the embedding endpoint answered invalid JSON": "errors.embeddingInvalidJson",
  "the embedding endpoint answered an unexpected shape": "errors.embeddingWrongShape",
  "the embedding model could not be probed": "errors.embeddingModelProbeFailed",
  "the embedding endpoint failed the probe": "errors.embeddingProbeFailed",
  "the embedding call failed": "errors.embeddingCallFailed",
  "embedding-not-configured": "errors.embeddingNotConfigured",
  "ai-disabled": "errors.aiDisabled",
  "provider kind 'fake' is a development tool; set NARRE_ALLOW_FAKE=1 to use it":
    "errors.providerFakeDisabled",
  [KEY_STORE_REMEDY]: "errors.keyStoreRemedy",
};

/** The dynamic sentences: the authored fixed prefix, the captured facts, the catalog key. */
const PATTERNS: ReadonlyArray<{
  pattern: RegExp;
  key: MessageKey;
  params: (match: RegExpExecArray) => Record<string, string | number>;
}> = [
  {
    pattern: /^the endpoint does not serve the model (.+)$/,
    key: "errors.providerModelNotFound",
    params: (match) => ({ model: match[1] ?? "" }),
  },
  {
    pattern: /^the endpoint answered (\d+)$/,
    key: "errors.providerAnswered",
    params: (match) => ({ status: match[1] ?? "" }),
  },
  {
    pattern: /^a half-configured .+ provider is refused; missing or unusable: (.+)$/,
    key: "errors.endpointMisconfigured",
    params: (match) => ({ field: match[1] ?? "" }),
  },
  {
    pattern: /^a .+ provider at a non-local endpoint refuses http:\/\//,
    key: "errors.endpointCleartext",
    params: () => ({}),
  },
  {
    pattern: /^a half-configured embedding endpoint is refused; missing or unusable: (.+)$/,
    key: "errors.endpointMisconfigured",
    params: (match) => ({ field: match[1] ?? "" }),
  },
  {
    pattern: /^an embedding endpoint at a non-local endpoint refuses http:\/\//,
    key: "errors.endpointCleartext",
    params: () => ({}),
  },
  {
    pattern: /^the embedding endpoint answered (\d+)$/,
    key: "errors.embeddingAnswered",
    params: (match) => ({ status: match[1] ?? "" }),
  },
  {
    pattern: /^the embedding vendor returned (\d+) vectors for (\d+) texts$/,
    key: "errors.embeddingVectorCount",
    params: (match) => ({
      vectors: Number(match[1]),
      texts: Number(match[2]),
    }),
  },
  {
    pattern: /^the embedding vendor answered (\d+) widths$/,
    key: "errors.embeddingWidths",
    params: (match) => ({ widths: Number(match[1]) }),
  },
  {
    pattern:
      /^a profile of kind '([^']*)' serves nothing; create an endpoint profile or activate a catalog entry$/,
    key: "errors.embeddingProfileKind",
    params: (match) => ({ kind: match[1] ?? "" }),
  },
  {
    pattern: /^the catalog carries no entry named (.+)$/,
    key: "errors.embeddingEntryUnknown",
    params: (match) => ({ entry: match[1] ?? "" }),
  },
  {
    pattern: /^entry (.+) is not pinned; NARRE_EMBEDDING_CATALOG names an unpinned row$/,
    key: "errors.embeddingEntryUnpinned",
    params: (match) => ({ entry: match[1] ?? "" }),
  },
  {
    pattern: /^model '(.+)' is not in the catalog; create a profile for a listed entry$/,
    key: "errors.embeddingModelNotInCatalog",
    params: (match) => ({ model: match[1] ?? "" }),
  },
  {
    pattern: /^model_revision '.*' does not match the catalog's pinned sha256 .+$/,
    key: "errors.embeddingRevisionMismatch",
    params: () => ({}),
  },
  {
    pattern: /^the keychain no longer holds the key stored under .+$/,
    key: "errors.keyUnavailable",
    params: () => ({}),
  },
  {
    pattern: /^cannot decrypt the key stored under .+$/,
    key: "errors.keyUnavailable",
    params: () => ({}),
  },
];

/** The fixed file/manifest faults an ONNX entry's configuration check names. */
function isEmbeddingFileProblem(text: string): boolean {
  return (
    text.includes(" is missing under ") ||
    text.startsWith("manifest.json ") ||
    text.startsWith("the manifest ") ||
    text.startsWith("the catalog pins ")
  );
}

/**
 * The catalog message one probe/test error string maps to. A null, empty,
 * unknown, or foreign string returns the safe generic fallback; the raw
 * string is never returned as a message key or user-visible copy.
 */
export function providerFailure(error: string | null | undefined): ProviderFailureMessage {
  if (error === null || error === undefined || error === "") return FALLBACK;
  const exact = EXACT[error];
  if (exact !== undefined) return { key: exact };
  for (const entry of PATTERNS) {
    const match = entry.pattern.exec(error);
    if (match !== null) {
      const params = entry.params(match);
      return Object.keys(params).length > 0 ? { key: entry.key, params } : { key: entry.key };
    }
  }
  if (isEmbeddingFileProblem(error)) return { key: "errors.embeddingModelFiles" };
  return FALLBACK;
}

/** The render-time reader: values resolve against the active language. */
export function useProviderFailureText(): (error: string | null | undefined) => string {
  const t = useTranslation();
  return useCallback(
    (error: string | null | undefined) => {
      const { key, params } = providerFailure(error);
      return t(key, params);
    },
    [t],
  );
}
