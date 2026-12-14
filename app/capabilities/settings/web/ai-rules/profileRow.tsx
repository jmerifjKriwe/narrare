/**
 * The embedding profile row, split out of embeddingSection.tsx: one
 * saved profile's test/delete doors.
 */

import { useTranslation } from "@shell/lib/i18n";
import type { MessageKey } from "@shell/lib/i18n";
import { Icon } from "@shell/ui/icons";
import { Spinner } from "@shell/ui/spinner";
import { type EmbeddingProfile, type WireError } from "../embeddingQuery";
import {
  BUTTON,
  CHIP,
  GHOST_BUTTON,
  CheckStamp,
  DeleteRefusalFace,
  TestRefusalFace,
} from "./embeddingShared";


/** One profile row: name, source, the snapshot's facts, the stamp, and the
 *  asks a non-active row owes — activate and, behind the question, delete. */
export function ProfileRow({
  profile,
  testingId,
  onTest,
  onActivate,
  onDelete,
  deleteError,
  testError,
  activatingId,
}: {
  profile: EmbeddingProfile;
  testingId: string | null;
  onTest: (id: string) => void;
  onActivate: (id: string) => void;
  onDelete: (profile: EmbeddingProfile) => void;
  deleteError: WireError | null;
  testError: WireError | null;
  activatingId: string | null;
}) {
  const t = useTranslation();
  const sourceKey: MessageKey =
    profile.kind === "onnx" ? "settings.ai.embedding.active.sourceApp" : "settings.ai.embedding.active.sourceEndpoint";
  const metaSegments = [
    profile.model,
    profile.dimensions !== null ? t("settings.ai.embedding.active.dimensions", { count: profile.dimensions }) : null,
    t("settings.ai.embedding.profiles.embeddedCount", { count: profile.embedded_documents }),
  ].filter((segment): segment is string => segment !== null);

  return (
    <div
      data-testid={`embedding-profile-${profile.id}`}
      className={`flex flex-col justify-between gap-3 rounded-[var(--radius-surface)] border bg-card px-4 py-3.5 sm:flex-row sm:items-center ${
        deleteError !== null || testError !== null ? "border-danger/40" : "border-border"
      }`}
    >
      <div className="min-w-0 space-y-1">
        <div className="flex flex-wrap items-center gap-2.5">
          <h3 className="text-emph font-semibold text-foreground">{profile.name}</h3>
          {profile.is_active && (
            <span className={`${CHIP} bg-success/10 text-success`}>{t("settings.ai.embedding.profiles.active")}</span>
          )}
          <span className={`${CHIP} bg-surface-container text-muted`}>{t(sourceKey)}</span>
        </div>
        <p className="text-meta tabular-nums text-muted">{metaSegments.join(" · ")}</p>
        {deleteError !== null && <DeleteRefusalFace error={deleteError} />}
        {testError !== null && <TestRefusalFace error={testError} />}
      </div>
      <div className="flex flex-wrap items-center gap-2 sm:shrink-0">
        <button
          type="button"
          data-testid={`embedding-test-${profile.id}`}
          disabled={testingId === profile.id}
          onClick={() => onTest(profile.id)}
          className={BUTTON}
        >
          {testingId === profile.id && <Spinner />}
          {testingId === profile.id
            ? t("settings.ai.embedding.profiles.testing")
            : profile.last_checked_at !== null && profile.last_check_ok === false
              ? t("settings.ai.embedding.profiles.retest")
              : t("settings.ai.embedding.profiles.test")}
        </button>
        <CheckStamp profile={profile} />
        {!profile.is_active && (
          <button
            type="button"
            data-testid={`embedding-profile-activate-${profile.id}`}
            disabled={activatingId === profile.id}
            onClick={() => onActivate(profile.id)}
            className={BUTTON}
          >
            {activatingId === profile.id && <Spinner />}
            {activatingId === profile.id
              ? t("settings.ai.embedding.catalog.activating")
              : t("settings.ai.embedding.profiles.activate")}
          </button>
        )}
        <button
          type="button"
          id={`embedding-profile-delete-${profile.id}`}
          data-testid={`embedding-profile-delete-${profile.id}`}
          onClick={() => onDelete(profile)}
          className={GHOST_BUTTON}
        >
          <Icon name="trash" size={13} />
          {t("settings.ai.embedding.profiles.delete")}
        </button>
      </div>
    </div>
  );
}
