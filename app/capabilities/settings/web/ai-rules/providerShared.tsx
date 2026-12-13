/**
 * The providers section's shared chrome, split out of
 * providersSection.tsx: class constants, the family face and the
 * refusal helpers it reads.
 */

import type { Model, Preset } from "@shell/lib/api/client";
import { CODE_KEY, codeOf } from "@shell/lib/api/errors";
import { formatNumber } from "@shell/lib/format";
import { catalogs } from "@shell/lib/generated/catalogs";
import { useTranslation } from "@shell/lib/i18n";
import type { MessageKey } from "@shell/lib/i18n";
import { type WireError } from "../aiRulesQuery";


export const FOCUS =
  "focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus";


export const INPUT =
  "h-9 w-full rounded border border-border bg-surface-container-lowest px-3 text-body text-foreground outline-none transition-shadow focus:border-focus focus:ring-1 focus:ring-focus";


export const BUTTON =
  `inline-flex items-center gap-1.5 rounded bg-soft px-3 py-1 text-label text-foreground transition-colors hover:bg-surface-container-high ${FOCUS}`;


export const GHOST_BUTTON =
  `rounded px-2.5 py-1 text-label text-danger transition-colors hover:bg-danger/10 ${FOCUS}`;


/** The 422 detail type the provider gate gives its cleartext scheme refusal.
 *  The type is the machine-readable half of the refusal: the face can speak
 *  the reason in the reader's language while the wire's English ``msg`` stays
 *  the API caller's sentence. */
const CLEARTEXT_REFUSAL_TYPE = "value_error.cleartext_refused";


/** Whether the 422 is the gate's cleartext scheme refusal. The detail is the
 *  field list the provider routes answer with; a refusal without that shape
 *  (another route's coded detail) is not this family. */
function isCleartextRefusal(error: WireError): boolean {
  const detail = error.detail;
  if (!Array.isArray(detail)) return false;
  return detail.some(
    (entry) =>
      typeof entry === "object" &&
      entry !== null &&
      (entry as { type?: unknown }).type === CLEARTEXT_REFUSAL_TYPE,
  );
}


/** The refusal family a wire error's status names: the copy the surface
 *  owes each code — 409 the guard, 502 the unreachable endpoint, 503 the
 *  key store, 422 the atelier's own refusal, anything else the loss-free
 *  line. */
export function familyKey(status: number | undefined): MessageKey {
  switch (status) {
    case 409:
      return "settings.ai.errors.guarded";
    case 502:
      return "settings.ai.errors.unreachable";
    case 503:
      return "settings.ai.errors.keystore";
    case 422:
      return "settings.refused";
    default:
      return "settings.ai.errors.generic";
  }
}


/** The blocking model names a coded guard put on the wire; empty when the
 *  refusal named none (the RESTRICT backstop cannot see them). */
function namedModels(error: WireError): string[] {
  const detail = error.detail;
  if (typeof detail !== "object" || detail === null) return [];
  const models = (detail as { models?: unknown }).models;
  return Array.isArray(models)
    ? models.filter((name): name is string => typeof name === "string")
    : [];
}


/** One blocking model's face: the card's display name with the identifier
 *  beside it, or the identifier alone where the row carries no display name.
 *  The wire's `models` fact is `coalesce(model, name)`, so either value may be
 *  what arrived — the identifier is matched first, as the coalesce preferred
 *  it, so a display name that merely spells another model's identifier cannot
 *  win by array order. A row the page does not hold is shown as it came. */
function namedFace(name: string, catalogue: Model[] | undefined): string {
  const row =
    catalogue?.find((candidate) => candidate.model === name) ??
    catalogue?.find((candidate) => candidate.name === name);
  if (row === undefined) return name;
  const display = row.name.trim();
  if (display === "") return name;
  if (row.model.trim() === "" || display === row.model) return display;
  return `${display} (${row.model})`;
}


/** The known ceiling an `output-profile` refusal names; null when the detail
 *  carries no finite numeric limit (a stale or foreign wire) — the generic
 *  sentence stands then, never an unformatted placeholder. */
function refusedLimit(error: WireError): number | null {
  const detail = error.detail;
  if (typeof detail !== "object" || detail === null) return null;
  const limit = (detail as { limit?: unknown }).limit;
  return typeof limit === "number" && Number.isFinite(limit) ? limit : null;
}


/** The backend's own sentence, when one rode the refusal, is not the face's
 *  copy: the family sentence speaks the reader's language, and the code — not
 *  the wire's English — is what names the refusal. A code with its own
 *  sentence (the named delete guard, the default model) wins; any other code
 *  wears the root sentence `CODE_KEY` names for it; a refusal without a code
 *  falls back to the status family. */
export function FamilyFace({
  error,
  family,
  catalogue,
}: {
  error: WireError | null;
  family?: MessageKey;
  catalogue?: Model[];
}) {
  const t = useTranslation();
  if (error === null) return null;
  const code = codeOf(error);
  const models = namedModels(error);
  const limit = code === "output-profile" ? refusedLimit(error) : null;
  let key: MessageKey;
  let params: Record<string, string> | undefined;
  if (family !== undefined) {
    key = family;
  } else if (isCleartextRefusal(error)) {
    key = "settings.ai.errors.cleartext";
  } else if (code === "output-profile" && limit !== null) {
    key = "settings.ai.profile.refusedLimit";
    params = { tokens: formatNumber(limit) };
  } else if (code === "provider-has-models" && models.length > 0) {
    key = "settings.ai.errors.guardedNamed";
    params = { models: models.map((name) => namedFace(name, catalogue)).join(", ") };
  } else if (code === "provider-has-models") {
    key = "settings.ai.errors.guarded";
  } else if (code === "default-profile") {
    key = "settings.ai.errors.defaultModel";
  } else if (code !== null) {
    key = CODE_KEY[code];
  } else {
    key = familyKey(error.status);
  }
  return (
    <div role="alert" className="space-y-1 rounded border border-danger/40 bg-panel px-3 py-2">
      <p className="text-meta text-danger">{t(key, params)}</p>
    </div>
  );
}


/** The create form's selection: a preset row (the endpoint facts it fills)
 *  or the free endpoint. The kind is never a free-typed word — the kernel's
 *  closed vocabulary answers through the preset, and the custom entry is an
 *  OpenAI-compatible endpoint. */
export type Selection = { kind: "preset"; preset: Preset } | { kind: "custom" };


/** The presets' note key rides the wire as a string; the catalog's own key
 *  union is the gate — a note the catalogs do not carry renders as nothing
 *  rather than as a broken lookup. */
export function isCatalogKey(key: string): key is MessageKey {
  return key in catalogs.en;
}
