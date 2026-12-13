/**
 * The embedding section's shared chrome, split out of
 * embeddingSection.tsx: the class constants, catalog helpers, check
 * stamp, refusal faces and spinner the cards compose.
 */

import { useLocalizedError } from "@shell/lib/api/errors";
import { formatDate } from "@shell/lib/format";
import { formatRelative } from "@shell/lib/time";
import { catalogs } from "@shell/lib/generated/catalogs";
import { useTranslation } from "@shell/lib/i18n";
import type { MessageKey } from "@shell/lib/i18n";
import { type CatalogEntry, type EmbeddingProfile, type WireError } from "../embeddingQuery";


export const FOCUS =
  "focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus";


export const INPUT =
  "h-9 w-full rounded border border-border bg-surface-container-lowest px-3 text-body text-foreground outline-none transition-shadow focus:border-focus focus:ring-1 focus:ring-focus";


export const BUTTON =
  `inline-flex items-center gap-1.5 rounded border border-border bg-card px-3 py-1 text-label text-foreground transition-colors hover:bg-surface-container ${FOCUS}`;


export const PRIMARY_BUTTON =
  `inline-flex items-center gap-1.5 rounded bg-primary px-3.5 py-1 text-label font-semibold text-primary-foreground shadow-sm transition-colors hover:opacity-95 ${FOCUS}`;


export const GHOST_BUTTON =
  `inline-flex items-center gap-1 rounded border border-danger/40 px-2.5 py-1 text-label text-danger transition-colors hover:bg-danger/10 ${FOCUS}`;


export const CHIP = "inline-flex items-center gap-1 rounded px-2 py-0.5 text-meta font-medium";


/** The licence notice key rides the wire as a string; the catalog's own key
 *  union is the gate (the presets' note-key precedent): a key the catalogs
 *  do not carry renders as the wire's raw id rather than a broken lookup. */
export function isCatalogKey(key: string): key is MessageKey {
  return key in catalogs.en;
}


export function entryName(entry: CatalogEntry, t: (key: MessageKey, params?: Record<string, string | number>) => string): string {
  return entry.label_key !== null && isCatalogKey(entry.label_key) ? t(entry.label_key) : entry.id;
}


/** One check's stamp (A6): the wire's pair answers, never a badge. */
export function CheckStamp({ profile }: { profile: EmbeddingProfile }) {
  const t = useTranslation();
  if (profile.last_checked_at === null) {
    return (
      <span data-testid="embedding-stamp" className="text-meta text-muted">
        {t("settings.ai.embedding.profiles.neverChecked")}
      </span>
    );
  }
  const absolute = Date.now() - Date.parse(profile.last_checked_at) >= 24 * 60 * 60 * 1000;
  if (absolute) {
    return (
      <span data-testid="embedding-stamp" className="text-meta text-muted">
        {t("settings.ai.embedding.profiles.lastCheckedAt", {
          date: formatDate(profile.last_checked_at, {
            day: "2-digit",
            month: "2-digit",
            year: "numeric",
            hour: "2-digit",
            minute: "2-digit",
          }),
        })}
      </span>
    );
  }
  return (
    <span data-testid="embedding-stamp" className="text-meta text-muted">
      {profile.last_check_ok
        ? t("settings.ai.embedding.profiles.lastChecked", { time: formatRelative(profile.last_checked_at) })
        : t("settings.ai.embedding.profiles.lastCheckFailed", { time: formatRelative(profile.last_checked_at) })}
    </span>
  );
}


/** The delete guards' refusal family, discriminated by the wire's own
 *  shapes (embedding_service.py / router.py): the count object is the
 *  in-use guard's coded 409; the active guard answers the plain-string 409
 *  (owner decision 3's fixed sentence); everything else — the 404, the key
 *  store's 503, the FK backstop's countless object — wears its localized
 *  family, never a guessed sentence. */
export function DeleteRefusalFace({ error }: { error: WireError }) {
  const t = useTranslation();
  const nameRefusal = useLocalizedError();
  const detail = error.detail as { count?: unknown } | undefined;
  const count = typeof detail === "object" && detail !== null && typeof detail.count === "number" ? detail.count : null;
  const activeGuard = error.status === 409 && typeof error.detail === "string";
  return (
    <div role="alert" data-testid="embedding-delete-refusal" className="rounded border border-danger/40 bg-panel px-3 py-2">
      <p className="text-meta text-danger">
        {count !== null
          ? t("settings.ai.embedding.profiles.deleteRefused", { count })
          : activeGuard
            ? t("settings.ai.embedding.profiles.deleteActive")
            : nameRefusal(error)}
      </p>
    </div>
  );
}


/** A stored-profile test's refusal: the notice form on the row that asked,
 *  named by the same localized reader as every other family. */
export function TestRefusalFace({ error }: { error: WireError }) {
  const nameRefusal = useLocalizedError();
  return (
    <div role="alert" data-testid="embedding-test-refusal" className="rounded border border-danger/40 bg-panel px-3 py-2">
      <p className="text-meta text-danger">{nameRefusal(error)}</p>
    </div>
  );
}


/** The busy face's spinner: a ring with one transparent quarter, turning
 *  (the sources archive's own shape). */
export function Spinner() {
  return <span aria-hidden="true" className="h-3.5 w-3.5 shrink-0 animate-spin rounded-full border border-current border-t-transparent" />;
}
