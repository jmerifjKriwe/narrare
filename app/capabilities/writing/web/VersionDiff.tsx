/**
 * The derived diff view (2.4 Task 3, design 5.3A/6.2/6.4, ledger row 5):
 * the side-by-side pane -- this version on the left, the compared text
 * (another version, or the saved live body labelled as such) on the
 * right -- paragraph cards per hunk, changed words marked inside a
 * replace pair, and the honest too-large face when a side is over the
 * paragraph cap. No highlight toggle: the draft's toggle only flipped
 * accept buttons (dropped, ledger row 17), the highlight is static.
 *
 * Marks come from each pair's server-decided ``kind`` (the opcode over
 * normal-form tokens), never from stored-token equality, and render
 * with the stored separators, so hard breaks survive. A replace whose
 * word pairs are null (cap, budget, dissimilar or unpaired) says so
 * honestly under the hunk instead of implying a word comparison.
 *
 * Restore is reachable here but owned by the history face: the button
 * hands the version back to `VersionHistory`'s confirmation -- the
 * section 6.2 flush gate with its dirty snapshot-first default door --
 * rather than restoring behind this pane's back. The diff itself is a
 * read: against=live compares against the saved body, never flushes.
 */
import { useTranslation } from "@shell/lib/i18n";
import { FOCUS } from "@shell/ui/card";

import { type DiffHunk, useSceneVersionDiffQuery } from "./structure";

const DOOR_BUTTON =
  "flex items-center gap-1 rounded-[var(--radius-control)] border border-border/70 bg-surface-container-low/40 px-2.5 py-1 text-meta text-muted transition-colors hover:text-foreground";

function ChangedWord({ side, token }: { side: "old" | "new"; token: string }) {
  return (
    <mark
      data-testid="version-diff-changed"
      className={side === "old" ? "bg-danger/20 px-0.5" : "bg-success/20 px-0.5"}
    >
      {token}
    </mark>
  );
}

/** One side of a replace hunk: paired paragraphs render their token
 * pairs -- the stored separator before each token, marked where the
 * pair's kind is not equal; any unpaired remainder (the server pairs
 * only cleanly 1:1 runs, so this is defensive) renders whole, marked. */
function ReplaceSide({ hunk, side }: { hunk: DiffHunk; side: "old" | "new" }) {
  const texts = side === "old" ? hunk.old_texts : hunk.new_texts;
  const pairs = hunk.word_pairs;
  return (
    <>
      {texts.map((text, index) => {
        const paragraphPairs = pairs?.[index];
        if (paragraphPairs === undefined) {
          return (
            <p key={index} className="whitespace-pre-wrap">
              <ChangedWord side={side} token={text} />
            </p>
          );
        }
        return (
          <p key={index} className="whitespace-pre-wrap">
            {paragraphPairs.map((pair, tokenIndex) => {
              const token = side === "old" ? pair.old : pair.new;
              const sep = side === "old" ? pair.old_sep_before : pair.new_sep_before;
              return (
                <span key={tokenIndex}>
                  {sep}
                  {token !== "" &&
                    (pair.kind !== "equal" ? <ChangedWord side={side} token={token} /> : token)}
                </span>
              );
            })}
          </p>
        );
      })}
    </>
  );
}

function PlainSide({ texts }: { texts: readonly string[] }) {
  return (
    <>
      {texts.map((text, index) => (
        <p key={index} className="whitespace-pre-wrap">
          {text}
        </p>
      ))}
    </>
  );
}

export function VersionDiff({
  sceneId,
  versionId,
  against,
  onRestoreRequest,
  onClose,
}: {
  /** The active scene whose versions are compared. */
  sceneId: string;
  /** The version on the left (the diff's subject). */
  versionId: string;
  /** The compared text's id, or ``live`` for the saved body. */
  against: string;
  /** Restore this version: hands back to the history face's section
   * 6.2 confirmation (flush gate, dirty snapshot-first door). */
  onRestoreRequest?: () => void;
  /** Close the diff pane back to the plain history list. */
  onClose?: () => void;
}) {
  const t = useTranslation();
  const diff = useSceneVersionDiffQuery(sceneId, versionId, against);

  const rightLabel =
    against === "live" ? t("writing.diff.savedText") : t("writing.diff.otherVersion");

  return (
    <section
      data-testid="version-diff"
      aria-label={t("writing.diff.title")}
      className="mt-4 rounded-[var(--radius-surface)] border border-border bg-surface-container-low/40 p-4 text-left"
    >
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-meta font-semibold text-foreground">{t("writing.diff.title")}</h3>
        <span className="ml-auto flex gap-2">
          {onRestoreRequest !== undefined && (
            <button
              type="button"
              data-testid="version-diff-restore"
              onClick={onRestoreRequest}
              className={`${DOOR_BUTTON} ${FOCUS}`}
            >
              {t("writing.diff.restore")}
            </button>
          )}
          {onClose !== undefined && (
            <button
              type="button"
              data-testid="version-diff-close"
              onClick={onClose}
              className={`${DOOR_BUTTON} ${FOCUS}`}
            >
              {t("writing.diff.close")}
            </button>
          )}
        </span>
      </div>

      <div className="mt-1 grid grid-cols-2 gap-2 text-meta text-muted">
        <span>{t("writing.diff.thisVersion")}</span>
        <span>{rightLabel}</span>
      </div>

      <div className="mt-3">
        {diff.isPending ? (
          <p className="text-meta text-muted">{t("writing.diff.loading")}</p>
        ) : diff.isError || diff.data === undefined ? (
          <div className="flex items-center gap-2 text-meta text-danger">
            <span>{t("writing.diff.unavailable")}</span>
            <button
              type="button"
              data-testid="version-diff-retry"
              onClick={() => void diff.refetch()}
              className={`${DOOR_BUTTON} ${FOCUS}`}
            >
              {t("writing.versions.retry")}
            </button>
          </div>
        ) : diff.data.too_large ? (
          <div
            data-testid="version-diff-too-large"
            className="rounded-[var(--radius-control)] border border-border/70 bg-panel px-3 py-2 text-meta"
          >
            <p className="font-semibold text-foreground">{t("writing.diff.tooLarge")}</p>
            <p className="mt-1 text-muted">{t("writing.diff.tooLargeBody")}</p>
          </div>
        ) : (
          <>
            <div className="space-y-2">
              {diff.data.hunks.map((hunk, index) => (
                <div key={index} data-testid="version-diff-hunk" data-kind={hunk.kind}>
                  <div className="grid gap-2 md:grid-cols-2">
                    <div className="rounded-[var(--radius-control)] border border-border/70 bg-panel px-3 py-2 text-meta text-foreground">
                      {hunk.kind === "replace" && hunk.word_pairs !== null ? (
                        <ReplaceSide hunk={hunk} side="old" />
                      ) : (
                        <PlainSide texts={hunk.old_texts} />
                      )}
                    </div>
                    <div className="rounded-[var(--radius-control)] border border-border/70 bg-panel px-3 py-2 text-meta text-foreground">
                      {hunk.kind === "replace" && hunk.word_pairs !== null ? (
                        <ReplaceSide hunk={hunk} side="new" />
                      ) : (
                        <PlainSide texts={hunk.new_texts} />
                      )}
                    </div>
                  </div>
                  {hunk.kind === "replace" && hunk.word_pairs === null && (
                    <p
                      data-testid="version-diff-words-uncompared"
                      className="mt-1 text-meta text-muted"
                    >
                      {t("writing.diff.wordByWordUnavailable")}
                    </p>
                  )}
                </div>
              ))}
            </div>
            <p className="mt-3 text-meta text-muted">
              {t("writing.diff.paragraphsAdded", { count: diff.data.paragraphs_added ?? 0 })}
              {" · "}
              {t("writing.diff.paragraphsRemoved", { count: diff.data.paragraphs_removed ?? 0 })}
            </p>
          </>
        )}
      </div>
    </section>
  );
}