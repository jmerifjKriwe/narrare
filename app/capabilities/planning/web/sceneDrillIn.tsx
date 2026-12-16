/**
 * The scene drill-in (W6 Task 4) — the storyboard's inspector dock, ported
 * from the owner-approved harmonized `three-act-storyboard-2` draft onto
 * the shell's tokens. The draft's read cards became the aggregate editor
 * the API's own shape demands: the PUT replaces the chapter's WHOLE scene
 * list, so the dock keeps a working copy — the per-scene edit dialog
 * applies into it, positions move by hand, scenes join with client-minted
 * ids and leave through the confirm — and one save commits the list in
 * its new order.
 *
 * The stale-version contract (Review Focus 1) is the save's own first
 * step: the dock snapshots the chapter's stamp at load and the save
 * mutation re-reads it before the PUT — a stamp that moved under the
 * snapshot refuses as the conflict face, which offers the fresh load (the
 * server's copy, the local answers dropped) or the honest overwrite
 * (last-writer-wins, named as the overwrite it is). The PUT carries the
 * same snapshot as `expected_version` (#930), so a write landing in the
 * pre-read's remaining window meets the server's compare and answers the
 * same face with the server's copy. The face carries the API's actual
 * answer, never a guess.
 *
 * The dock imports no other capability (rule 1): the aggregate arrives
 * through the fan-out seam (`useNovelScenes`'s per-chapter entry), and
 * the workspace door is the shell's own route.
 */
import { Link } from "@tanstack/react-router";
import { useEffect, useMemo, useRef, useState } from "react";

import type { SceneAggregate, StoryboardChapter } from "@shell/lib/api/client";
import { formatNumber } from "@shell/lib/format";
import { useTranslation, type MessageKey } from "@shell/lib/i18n";
import { SceneVersionConflict, useSaveChapterScenes, type SceneDraft } from "./planningQuery";
import { FOCUS } from "@shell/ui/card";
import { Spinner } from "@shell/ui/spinner";
import { Icon } from "@shell/ui/icons";

import { LinkDialog, sceneDisplayTitle, SceneEditDialog, RemoveSceneDialog } from "./storyboardDialogs";

/** The status chip's tone per real lifecycle state — the causality strip's
 *  own mapping: complete in the success tone, planned quiet in the muted
 *  ink that clears AA on the chip's ground (the hairline token is an edge,
 *  never text ink). */
const STATUS_CHIP: Record<string, string> = {
  complete: "bg-surface-container text-success",
  in_progress: "bg-secondary/15 text-foreground",
  planned: "bg-surface-container text-muted",
};

/** A client-minted id for a scene the draft adds: the diff treats an id
 *  no row owns as a creation, so the mint IS the create — no claim step.
 *  randomUUID preferred; a runtime without it gets getRandomValues —
 *  universal among crypto-having runtimes — 16 crypto-random bytes
 *  dressed as the UUID the schema's own id field demands
 *  (`SceneUpsert.id: UUID`; a plain hex line would 422 the whole
 *  add-scene flow). Both lookups guard the same way: no crypto at all
 *  has no honest answer, and refuses instead of minting an id the
 *  server would refuse anyway. */
function mintSceneId(): string {
  if (typeof globalThis.crypto?.randomUUID === "function") {
    return globalThis.crypto.randomUUID();
  }
  const bytes = globalThis.crypto?.getRandomValues?.(new Uint8Array(16));
  if (bytes === undefined) {
    throw new Error("a scene id needs crypto randomness and no crypto is available");
  }
  const versionByte = bytes[6];
  if (versionByte !== undefined) bytes[6] = (versionByte & 0x0f) | 0x40;
  const variantByte = bytes[8];
  if (variantByte !== undefined) bytes[8] = (variantByte & 0x3f) | 0x80;
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

/** The whole list as one comparable line: the dirty check and the PUT's
 *  body read the same truth — fields, order, membership. */
function serialize(scenes: readonly SceneDraft[]): string {
  return scenes
    .map((scene) =>
      [scene.id, scene.scene_id ?? "", scene.confirm_link ? "1" : "0", scene.title, scene.purpose, scene.conflict, scene.resolution, scene.beats.join("\u0001"), scene.status].join("\u0002"),
    )
    .join("\u0003");
}

/** The working copy from the server's rows: the PUT's own shape, position
 *  implied by the array (the server renumbers 1..N). The draft title is
 *  always the plan's own.
 *
 *  Design Decision #11 is a DISPLAY rule: a linked entry shows the written
 *  scene's manuscript title (derived through `manuscriptById`), while the
 *  plan's title stays with the plan. Substituting the manuscript title here
 *  would write it back through the PUT and permanently erase the plan's
 *  word — and an unlink would keep a title the writer never planned. */
function draftFrom(aggregate: SceneAggregate): SceneDraft[] {
  return aggregate.scenes.map((scene) => ({
    id: scene.id,
    scene_id: scene.scene_id ?? null,
    confirm_link: false,
    title: scene.title,
    purpose: scene.purpose,
    conflict: scene.conflict,
    resolution: scene.resolution,
    beats: [...scene.beats],
    status: scene.status,
  }));
}

/** One written scene of the chapter — the aggregate's manuscript row. */
type ManuscriptScene = SceneAggregate["manuscript_scenes"][number];

/** What the dock displays, in manuscript order: a written scene with its
 *  linked plan (or unplanned), then the planned-only plans. `planIndex` is
 *  the row's place in the working copy the save PUTs; the display order is
 *  the manuscript's, never the plan positions'. */
type DisplayEntry =
  | { kind: "linked"; scene: SceneDraft; planIndex: number; position: number }
  | { kind: "plannedOnly"; scene: SceneDraft; planIndex: number; position: number }
  | { kind: "unplanned"; manuscript: ManuscriptScene };

export function SceneDrillIn({
  novelId,
  chapter,
  aggregate,
  scenesFailed,
  onRetryScenes,
  onDirtyChange,
}: {
  novelId: string;
  chapter: StoryboardChapter | null;
  /** The chapter's fan entry — the same cache the save invalidates. */
  aggregate: SceneAggregate | undefined;
  scenesFailed: boolean;
  onRetryScenes: () => void;
  /** The dock's dirtiness, reported upward: the page guards the chapter
   *  switch behind its own confirm while a copy stands unsaved. */
  onDirtyChange: (dirty: boolean) => void;
}) {
  const t = useTranslation();
  const saveScenes = useSaveChapterScenes(novelId);

  // The working copy: null is clean — the dock shows the server's rows.
  const [draft, setDraft] = useState<SceneDraft[] | null>(null);
  // The stamp the copy was loaded under — the save compares against it.
  const [snapshot, setSnapshot] = useState<string | null>(null);
  const [editIndex, setEditIndex] = useState<number | null>(null);
  const [removeIndex, setRemoveIndex] = useState<number | null>(null);
  // The link picker's two directions: a planned-only row choosing a written
  // scene (the row's id), an unplanned scene choosing a plan (the scene's id).
  const [linkSceneRowId, setLinkSceneRowId] = useState<string | null>(null);
  const [linkPlanSceneId, setLinkPlanSceneId] = useState<string | null>(null);
  // The mode of the attempt the failed face would retry: a conflict's
  // overwrite must retry AS the overwrite — a bare retry would re-run the
  // version check against the stamp that already moved and bounce straight
  // back into the conflict face.
  const lastOverwrite = useRef(false);

  const chapterId = chapter?.chapter_id ?? null;

  // A chapter switch (and the first mount) folds the copy: the editor
  // edits one chapter at a time, and a stale copy must not leak across
  // the boundary. The failed attempt retires with it — its error face and
  // its overwrite mode belong to the chapter that earned them, and a
  // retry standing into the next chapter's save would leave as an
  // unversioned PUT.
  // biome-ignore lint/correctness/useExhaustiveDependencies: chapterId is the deliberate re-run key, not a value the body reads — a chapter switch must reset the editor (the WorkspacePage novelId reset's own pattern).
  useEffect(() => {
    setDraft(null);
    setSnapshot(null);
    setEditIndex(null);
    setRemoveIndex(null);
    setLinkSceneRowId(null);
    setLinkPlanSceneId(null);
    saveScenes.reset();
    lastOverwrite.current = false;
  }, [chapterId]);

  // The snapshot follows the server's rows while the copy is clean — the
  // stamp the NEXT save compares against, recaptured after every refetch
  // (its own save, another surface's, the conflict's fresh load).
  useEffect(() => {
    if (draft === null && aggregate !== undefined && chapter !== null && aggregate.chapter_id === chapter.chapter_id) {
      setSnapshot(aggregate.version_updated_at);
    }
  }, [draft, aggregate, chapter]);

  // The rows the dock shows: the copy while it stands, the server's
  // otherwise — one order, one truth per moment.
  const rows = useMemo<SceneDraft[]>(
    () => draft ?? (aggregate !== undefined && chapter !== null && aggregate.chapter_id === chapter.chapter_id ? draftFrom(aggregate) : []),
    [draft, aggregate, chapter],
  );
  const serverRows = useMemo<SceneDraft[]>(
    () => (aggregate !== undefined && chapter !== null && aggregate.chapter_id === chapter.chapter_id ? draftFrom(aggregate) : []),
    [aggregate, chapter],
  );
  const manuscriptById = useMemo(
    () => new Map((aggregate?.manuscript_scenes ?? []).map((scene) => [scene.id, scene])),
    [aggregate],
  );
  /** The written scene's title for a linked row — undefined for a
   *  planned-only row or a link the fan no longer lists. Display only. */
  function manuscriptTitleOf(scene: SceneDraft): string | undefined {
    if (scene.scene_id === null || scene.scene_id === undefined) return undefined;
    return manuscriptById.get(scene.scene_id)?.title;
  }
  /** The title a row shows: a linked plan reads the written scene's title
   *  (Decision #11 is a display rule), a planned-only row its own. The draft
   *  keeps the plan's title throughout, so this never feeds the PUT. */
  function displayTitleOf(scene: SceneDraft): string {
    return sceneDisplayTitle(t, scene, manuscriptTitleOf(scene));
  }
  // The written scenes no plan links — the dock speaks them as unplanned
  // rows, and their count never hides behind the plans.
  const linkedSceneIds = useMemo(
    () =>
      new Set(
        rows
          .map((scene) => scene.scene_id)
          .filter((sceneId): sceneId is string => sceneId !== null),
      ),
    [rows],
  );
  const unplannedScenes = useMemo(
    () => (aggregate?.manuscript_scenes ?? []).filter((scene) => !linkedSceneIds.has(scene.id)),
    [aggregate, linkedSceneIds],
  );
  // The one-time migration's live links, per plan and scene — the badge and
  // its confirm door stand only while the working row still points at the
  // scene the migration paired, so an unsaved unlink drops them at once.
  const backfillLinks = useMemo(
    () =>
      new Map(
        (aggregate?.scenes ?? [])
          .filter((scene) => scene.scene_id !== null && scene.link_source === "backfill")
          .map((scene) => [scene.id, scene.scene_id]),
      ),
    [aggregate],
  );
  const plannedOnlyRows = useMemo(
    () =>
      rows
        .map((scene, index) => ({ scene, index }))
        .filter(({ scene }) => scene.scene_id === null),
    [rows],
  );
  // The planned-only subset's working-copy indexes, in order — the reorder
  // doors move a plan among these only; a written scene's order is the
  // manuscript's.
  const plannedOnlyIndexes = useMemo(
    () => plannedOnlyRows.map(({ index }) => index),
    [plannedOnlyRows],
  );
  // The display order (design Decision #4): the manuscript leads in its own
  // order — each written scene with its linked plan, or as an unplanned row
  // — and the planned-only plans close the list in plan order. The working
  // copy's order stays the save's order; only what stands where moves.
  const displayEntries = useMemo<DisplayEntry[]>(() => {
    const linkedByScene = new Map<string, { scene: SceneDraft; planIndex: number }>();
    rows.forEach((scene, planIndex) => {
      if (scene.scene_id != null) linkedByScene.set(scene.scene_id, { scene, planIndex });
    });
    const entries: DisplayEntry[] = [];
    for (const manuscript of aggregate?.manuscript_scenes ?? []) {
      const linked = linkedByScene.get(manuscript.id);
      if (linked !== undefined) {
        linkedByScene.delete(manuscript.id);
        entries.push({ kind: "linked", ...linked, position: entries.length + 1 });
      } else {
        entries.push({ kind: "unplanned", manuscript });
      }
    }
    // A linked plan whose scene the fan no longer lists stays visible behind
    // the written scenes rather than vanishing from the dock.
    for (const leftover of linkedByScene.values()) {
      entries.push({ kind: "linked", ...leftover, position: entries.length + 1 });
    }
    rows.forEach((scene, planIndex) => {
      if (scene.scene_id === null) {
        entries.push({ kind: "plannedOnly", scene, planIndex, position: entries.length + 1 });
      }
    });
    return entries;
  }, [rows, aggregate]);
  const dirty = draft !== null && serialize(draft) !== serialize(serverRows);
  const conflict = saveScenes.error instanceof SceneVersionConflict;
  const busy = saveScenes.isPending;
  const failed = saveScenes.error !== null && !conflict;

  // The dirtiness rides upward as it changes: the page's chapter-switch
  // guard reads it, so an unsaved copy never folds behind a silent card.
  // The cleanup retires the report with the dock: a body swap (an outage
  // face, a pending refetch) folds the copy silently, and the page's
  // route blocker must not keep guarding a copy that no longer stands.
  useEffect(() => {
    onDirtyChange(dirty);
    return () => onDirtyChange(false);
  }, [dirty, onDirtyChange]);

  function beginDraft(): SceneDraft[] {
    const standing = draft ?? serverRows;
    return standing;
  }

  /** A link lands in the working copy; the aggregate PUT is its save. */
  function setRowSceneId(rowId: string, sceneId: string | null) {
    const standing = beginDraft();
    setDraft(
      standing.map((scene) =>
        scene.id === rowId
          ? {
              ...scene,
              scene_id: sceneId,
              confirm_link: sceneId === null ? false : scene.confirm_link,
              // The plan's own title is untouched: the linked row's display
              // derives the manuscript title, and an unlink falls back to
              // the plan's preserved word.
            }
          : scene,
      ),
    );
  }

  /** The two link doors both close the picker and hand back the pick. */
  function closeLinkDialogs() {
    setLinkSceneRowId(null);
    setLinkPlanSceneId(null);
  }

  function save(overwrite = false) {
    if (draft === null || snapshot === null || chapter === null) return;
    lastOverwrite.current = overwrite;
    saveScenes.mutate(
      { chapterId: chapter.chapter_id, scenes: draft, expectedVersion: snapshot, overwrite },
      { onSuccess: () => setDraft(null) },
    );
  }

  /** The dock's placeholder face — no chapter stands selected. */
  if (chapter === null) {
    return (
      <aside
        data-testid="drill-in"
        aria-label={t("planning.storyboard.drillInTitle")}
        className="flex w-full flex-col gap-3 rounded-[var(--radius-surface)] border border-rule bg-panel p-4 shadow-card xl:w-[22rem] xl:shrink-0"
      >
        <span className="text-eyebrow font-bold uppercase tracking-wider text-muted">
          {t("planning.storyboard.drillInTitle")}
        </span>
        <p className="text-meta leading-relaxed text-muted">{t("planning.storyboard.drillInNone")}</p>
      </aside>
    );
  }

  /** One plan row at the manuscript position its scene holds (or in the
   *  planned-only tail). `planIndex` is the row's place in the working copy
   *  — the reorder doors and the edit/remove dialogs read it; `position` is
   *  what the writer sees. */
  function planCard(scene: SceneDraft, planIndex: number, position: number) {
    const plannedOnly = scene.scene_id === null;
    const plannedAt = plannedOnlyIndexes.indexOf(planIndex);
    const canMoveUp = plannedOnly && plannedAt > 0;
    const canMoveDown =
      plannedOnly && plannedAt >= 0 && plannedAt < plannedOnlyIndexes.length - 1;
    // Move this row one place among the planned-only subset, swapping
    // only when both places stand in the working copy.
    function movePlanned(delta: -1 | 1) {
      if (delta < 0 && !canMoveUp) return;
      if (delta > 0 && !canMoveDown) return;
      const standing = beginDraft();
      const neighbor = plannedOnlyIndexes[plannedAt + delta];
      const moved = [...standing];
      const current = moved[planIndex];
      const other = neighbor === undefined ? undefined : moved[neighbor];
      if (neighbor !== undefined && current !== undefined && other !== undefined) {
        moved[planIndex] = other;
        moved[neighbor] = current;
      }
      setDraft(moved);
    }
    return (
  <article
    key={scene.id}
    data-testid="drill-in-scene"
    className="flex flex-col gap-1.5 rounded-[var(--radius-control)] border border-rule bg-card p-3 shadow-card"
  >
    <div className="flex items-center justify-between gap-2">
      <span className="text-label font-semibold leading-snug text-foreground">
        {t("planning.storyboard.sceneLabel", {
          chapter: chapterNumber,
          position,
          title: displayTitleOf(scene),
        })}
      </span>
      <span className={`shrink-0 rounded-[var(--radius-control)] px-1.5 py-0.5 font-mono text-eyebrow font-medium ${STATUS_CHIP[scene.status] ?? STATUS_CHIP.planned}`}>
        {t(`planning.sceneStatus.${scene.status}` as MessageKey)}
      </span>
    </div>
    {scene.scene_id === null && (
      <span className="w-fit rounded-[var(--radius-control)] bg-surface-container px-1.5 py-0.5 text-eyebrow font-medium text-muted">
        {t("planning.storyboard.plannedOnly")}
      </span>
    )}
    {(scene.scene_id !== null && backfillLinks.get(scene.id) === scene.scene_id) && (
      <div className="rounded-[var(--radius-control)] border border-rule bg-surface-container-low px-2 py-1.5">
        <span className="flex items-center gap-1 text-eyebrow font-semibold text-foreground">
          <span aria-hidden="true" className="text-primary">
            <Icon name="spark" size={12} />
          </span>
          {t("planning.storyboard.autoLinked")}
        </span>
        <p className="mt-0.5 text-eyebrow leading-snug text-muted">
          {t("planning.storyboard.autoLinkedNote")}
        </p>
      </div>
    )}
    <div className="flex flex-col gap-0.5 text-label leading-snug text-muted">
      <div>
        <strong className="font-semibold text-primary">{t("planning.storyboard.purpose")}:</strong>{" "}
        {scene.purpose.trim() === "" ? "—" : scene.purpose}
      </div>
      <div>
        <strong className="font-semibold text-primary">{t("planning.storyboard.conflict")}:</strong>{" "}
        {scene.conflict.trim() === "" ? "—" : scene.conflict}
      </div>
      <div>
        <strong className="font-semibold text-primary">{t("planning.storyboard.resolutionField")}:</strong>{" "}
        {scene.resolution.trim() === "" ? "—" : scene.resolution}
      </div>
    </div>
    <div className="border-t border-rule/60 pt-1">
      <span className="mb-1 block text-eyebrow font-bold uppercase tracking-wider text-muted">
        {t("planning.storyboard.beats")}
      </span>
      <ul className="flex flex-col gap-0.5">
        {scene.beats.map((beat, at) => (
          <li key={`${at}-${beat}`} className="flex items-center gap-1.5 text-meta text-muted">
            <span aria-hidden="true" className="h-1.5 w-1.5 shrink-0 rounded-full bg-primary/60" />
            {beat}
          </li>
        ))}
      </ul>
    </div>
    {/* The link doors: a planned-only entry picks the written
        scene it belongs to, a linked entry its unlink and a backfill
        link its confirm. All ride the working copy and the one save. */}
    <div className="flex flex-wrap items-center gap-1 border-t border-rule/60 pt-1.5">
      {scene.scene_id === null && (
        <button
          type="button"
          id={`drill-link-scene-${scene.id}`}
          data-testid={`link-scene-${scene.id}`}
          disabled={busy}
          onClick={() => setLinkSceneRowId(scene.id)}
          className={`inline-flex min-h-6 items-center gap-1 rounded-[var(--radius-control)] border border-rule px-2 py-0.5 text-meta font-medium text-primary transition-colors hover:bg-surface-container ${FOCUS} ${busy ? "cursor-not-allowed opacity-60" : ""}`}
        >
          <Icon name="unfoldMore" size={12} /> {t("planning.storyboard.linkScene")}
        </button>
      )}
      {(scene.scene_id !== null && backfillLinks.get(scene.id) === scene.scene_id) && (
        <button
          type="button"
          data-testid={`confirm-link-${scene.id}`}
          disabled={busy}
          onClick={() => {
            const standing = beginDraft();
            setDraft(
              standing.map((row) =>
                row.id === scene.id ? { ...row, confirm_link: true } : row,
              ),
            );
          }}
          className={`inline-flex min-h-6 items-center gap-1 rounded-[var(--radius-control)] bg-secondary/20 px-2 py-0.5 text-meta font-medium text-foreground transition-colors hover:bg-secondary/30 ${FOCUS} ${busy ? "cursor-not-allowed opacity-60" : ""}`}
        >
          <Icon name="check" size={12} /> {t("planning.storyboard.confirmLink")}
        </button>
      )}
      {scene.scene_id !== null && (
        <button
          type="button"
          data-testid={`unlink-scene-${scene.id}`}
          disabled={busy}
          onClick={() => setRowSceneId(scene.id, null)}
          className={`inline-flex min-h-6 items-center gap-1 rounded-[var(--radius-control)] border border-rule px-2 py-0.5 text-meta text-muted transition-colors hover:bg-surface-container ${FOCUS} ${busy ? "cursor-not-allowed opacity-60" : ""}`}
        >
          <Icon name="cross" size={12} /> {t("planning.storyboard.unlinkScene")}
        </button>
      )}
    </div>
    {/* The row's controls: order (planned-only rows only — a written
        scene's order is the manuscript's), edit and remove, all held
        while the save is in flight so no edit can slip into a copy the
        PUT's success would fold away. */}
    <div className="flex items-center justify-between gap-1 border-t border-rule/60 pt-1.5">
      <div className="flex items-center gap-0.5">
        {plannedOnly && (
          <>
            <button
              type="button"
              disabled={!canMoveUp || busy}
              aria-label={t("planning.storyboard.moveUp")}
              onClick={() => movePlanned(-1)}
              className={`flex h-6 w-6 items-center justify-center rounded-[var(--radius-control)] text-muted transition-colors hover:text-foreground ${FOCUS} ${!canMoveUp || busy ? "cursor-not-allowed opacity-40" : ""}`}
            >
              <Icon name="expandLess" size={14} />
            </button>
            <button
              type="button"
              disabled={!canMoveDown || busy}
              aria-label={t("planning.storyboard.moveDown")}
              onClick={() => movePlanned(1)}
              className={`flex h-6 w-6 items-center justify-center rounded-[var(--radius-control)] text-muted transition-colors hover:text-foreground ${FOCUS} ${!canMoveDown || busy ? "cursor-not-allowed opacity-40" : ""}`}
            >
              <Icon name="chevronDown" size={14} />
            </button>
          </>
        )}
      </div>
      <div className="flex items-center gap-1">
        <button
          type="button"
          id={`drill-scene-${scene.id}-edit`}
          disabled={busy}
          onClick={() => setEditIndex(planIndex)}
          className={`inline-flex min-h-6 items-center gap-1 rounded-[var(--radius-control)] border border-rule px-2 py-0.5 text-meta font-medium text-primary transition-colors hover:bg-surface-container ${FOCUS} ${busy ? "cursor-not-allowed opacity-60" : ""}`}
        >
          <Icon name="editNote" size={13} /> {t("planning.storyboard.editScene")}
        </button>
        <button
          type="button"
          id={`drill-scene-${scene.id}-remove`}
          disabled={busy}
          aria-label={t(
            scene.scene_id !== null
              ? "planning.storyboard.removeLinkedPlan"
              : "planning.storyboard.removeScene",
          )}
          onClick={() => setRemoveIndex(planIndex)}
          className={`flex h-6 w-6 items-center justify-center rounded-[var(--radius-control)] text-muted transition-colors hover:text-danger ${FOCUS} ${busy ? "cursor-not-allowed opacity-40" : ""}`}
        >
          <Icon name="trash" size={13} />
        </button>
      </div>
    </div>
  </article>
    );
  }

  /** One written scene without a plan, at its manuscript position. */
  function unplannedCard(scene: ManuscriptScene) {
    return (
  <article
    key={scene.id}
    data-testid={`drill-in-unplanned-${scene.id}`}
    className="flex flex-col gap-1.5 rounded-[var(--radius-control)] border border-dashed border-rule bg-card p-3 shadow-card"
  >
    <div className="flex items-start justify-between gap-2">
      <span className="text-label font-semibold leading-snug text-foreground">
        {scene.title.trim() === "" ? t("planning.storyboard.untitledScene") : scene.title}
      </span>
      <span className="shrink-0 rounded-[var(--radius-control)] bg-surface-container px-1.5 py-0.5 text-eyebrow font-medium text-muted">
        {t("planning.storyboard.unplannedScene")}
      </span>
    </div>
    <div className="flex flex-wrap items-center gap-1 border-t border-rule/60 pt-1.5">
      <button
        type="button"
        data-testid={`plan-from-scene-${scene.id}`}
        disabled={busy}
        onClick={() => {
          const standing = beginDraft();
          setDraft([
            ...standing,
            {
              id: mintSceneId(),
              scene_id: scene.id,
              confirm_link: false,
              title: scene.title,
              purpose: "",
              conflict: "",
              resolution: "",
              beats: [],
              status: "planned",
            },
          ]);
        }}
        className={`inline-flex min-h-6 items-center gap-1 rounded-[var(--radius-control)] bg-primary px-2 py-0.5 text-meta font-medium text-primary-foreground shadow-card transition-[opacity,background-color] hover:opacity-95 ${FOCUS} ${busy ? "cursor-not-allowed opacity-60" : ""}`}
      >
        <Icon name="plus" size={12} /> {t("planning.storyboard.addPlanForScene")}
      </button>
      {plannedOnlyRows.length > 0 && (
        <button
          type="button"
          id={`drill-link-plan-${scene.id}`}
          data-testid={`link-plan-${scene.id}`}
          disabled={busy}
          onClick={() => setLinkPlanSceneId(scene.id)}
          className={`inline-flex min-h-6 items-center gap-1 rounded-[var(--radius-control)] border border-rule px-2 py-0.5 text-meta font-medium text-primary transition-colors hover:bg-surface-container ${FOCUS} ${busy ? "cursor-not-allowed opacity-60" : ""}`}
        >
          <Icon name="unfoldMore" size={12} /> {t("planning.storyboard.linkPlan")}
        </button>
      )}
    </div>
  </article>
    );
  }

  const chapterNumber = chapter.position + 1;
  const editManuscriptTitle =
    editIndex !== null && rows[editIndex] !== undefined ? manuscriptTitleOf(rows[editIndex]) : undefined;
  const removeManuscriptTitle =
    removeIndex !== null && rows[removeIndex] !== undefined ? manuscriptTitleOf(rows[removeIndex]) : undefined;

  return (
    <aside
      data-testid="drill-in"
      aria-label={t("planning.storyboard.drillInTitle")}
      className="flex max-h-[70vh] w-full flex-col gap-3 overflow-y-auto rounded-[var(--radius-surface)] border border-rule bg-panel p-4 shadow-card xl:max-h-full xl:w-[22rem] xl:shrink-0"
    >
      {/* The header — the draft's eyebrow row, chip, serif title and meta. */}
      <div className="flex flex-col gap-1 border-b border-rule pb-3">
        <div className="flex items-center justify-between gap-2">
          <span className="text-eyebrow font-bold uppercase tracking-wider text-muted">
            {t("planning.storyboard.drillInTitle")}
          </span>
          <span className="rounded-full bg-secondary/15 px-2 py-0.5 font-mono text-eyebrow font-bold text-foreground">
            {t("planning.storyboard.drillInChip", { position: chapterNumber, count: aggregate?.counts.written ?? 0 })}
          </span>
        </div>
        <h3 className="[font-family:var(--font-serif)] text-body font-semibold text-primary">
          {chapter.title.trim() === "" ? t("planning.crud.untitledChapter") : chapter.title}
        </h3>
        <p className="text-meta text-muted">
          {t("planning.storyboard.drillInMeta", {
            words: formatNumber(chapter.word_count),
            status: t(`planning.sync.${chapter.sync_status}` as MessageKey),
          })}
        </p>
      </div>

      {/* The rows — or the honest faces a broken fan owes. */}
      {scenesFailed ? (
        <div className="flex items-center gap-2 text-meta text-muted">
          <span aria-hidden="true" className="text-warning">
            <Icon name="warning" size={13} />
          </span>
          <span>{t("planning.storyboard.scenesUnavailable")}</span>
          <button
            type="button"
            onClick={onRetryScenes}
            className={`inline-flex min-h-6 items-center font-medium text-primary underline underline-offset-2 transition-colors hover:text-foreground ${FOCUS}`}
          >
            {t("planning.storyboard.retry")}
          </button>
        </div>
      ) : aggregate === undefined ? (
        <p role="status" className="text-meta text-muted">
          {t("planning.storyboard.loading")}
        </p>
      ) : (
        <div className="flex flex-col gap-2.5">


          {/* The entries — written scenes in manuscript order, then the
              planned-only plans. */}
          {displayEntries.map((entry) =>
            entry.kind === "unplanned"
              ? unplannedCard(entry.manuscript)
              : planCard(entry.scene, entry.planIndex, entry.position),
          )}


          {rows.length === 0 && unplannedScenes.length === 0 && (
            <p data-testid="drill-in-empty" className="text-meta leading-relaxed text-muted">
              {t("planning.storyboard.drillInEmpty")}
            </p>
          )}

          {/* The add door — a scene is born in the copy, minted and
              untitled; the PUT is its create. Held while a save is in
              flight, like every other edit into the copy. */}
          <button
            type="button"
            disabled={busy}
            onClick={() => {
              const standing = beginDraft();
              setDraft([
                ...standing,
                { id: mintSceneId(), scene_id: null, confirm_link: false, title: "", purpose: "", conflict: "", resolution: "", beats: [], status: "planned" },
              ]);
            }}
            className={`flex w-full items-center justify-center gap-1.5 rounded-[var(--radius-control)] border border-rule bg-card py-2 text-label text-primary shadow-card transition-colors hover:bg-surface-container ${FOCUS} ${busy ? "cursor-not-allowed opacity-60" : ""}`}
          >
            <Icon name="plus" size={15} />
            {t("planning.storyboard.addScene", { position: chapterNumber })}
          </button>
        </div>
      )}

      {/* The save bar — the copy's commit, or the conflict's own face. */}
      {(dirty || conflict || failed) && draft !== null && (
        <div className="mt-auto flex flex-col gap-2 border-t border-rule pt-2">
          {conflict && (
            <div data-testid="drill-in-conflict" role="alert" className="space-y-1.5 rounded-[var(--radius-control)] border border-warning/50 bg-surface-container-low p-2.5">
              <div className="flex items-center gap-1.5 text-meta font-semibold text-foreground">
                <span aria-hidden="true" className="text-warning">
                  <Icon name="warning" size={14} />
                </span>
                {t("planning.storyboard.conflictTitle")}
              </div>
              <p className="text-meta leading-snug text-muted">{t("planning.storyboard.conflictBody")}</p>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => {
                    // The copy folds onto the reloaded rows AND the spent
                    // attempt retires with it: a stale conflict face over
                    // the next edit would hide the honest save bar and
                    // offer only its own unversioned overwrite.
                    setDraft(null);
                    saveScenes.reset();
                  }}
                  className={`rounded-[var(--radius-sm)] border border-border px-2 py-1 text-meta font-medium text-foreground transition-colors hover:bg-surface-container ${FOCUS}`}
                >
                  {t("planning.storyboard.conflictReload")}
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => save(true)}
                  className={`rounded-[var(--radius-control)] bg-primary px-2 py-1 text-meta font-medium text-primary-foreground shadow-card transition-[opacity,background-color] hover:opacity-95 ${FOCUS} ${busy ? "cursor-not-allowed opacity-60" : ""}`}
                >
                  {t("planning.storyboard.conflictOverwrite")}
                </button>
              </div>
            </div>
          )}
          {failed && (
            <div role="alert" className="rounded-[var(--radius-control)] border border-rule border-l-2 border-l-danger bg-surface-container-lowest p-2.5">
              <p className="text-meta leading-tight text-foreground">{t("planning.crud.error")}</p>
              <button
                type="button"
                onClick={() => save(lastOverwrite.current)}
                className={`mt-1 inline-flex min-h-6 items-center gap-1 text-meta font-medium text-primary underline underline-offset-2 transition-colors hover:text-foreground ${FOCUS}`}
              >
                {t("planning.storyboard.retry")}
                <Icon name="refresh" size={12} />
              </button>
            </div>
          )}
          {dirty && !conflict && (
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={busy}
                onClick={() => setDraft(null)}
                className={`rounded-[var(--radius-sm)] border border-border px-2.5 py-1.5 text-meta text-muted transition-colors hover:bg-surface-container-low ${FOCUS} ${busy ? "cursor-not-allowed opacity-50" : ""}`}
              >
                {t("planning.storyboard.discardAggregate")}
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => save()}
                className={`inline-flex flex-1 items-center justify-center gap-1.5 rounded-[var(--radius-control)] bg-primary px-3 py-1.5 text-meta font-medium text-primary-foreground shadow-card transition-[opacity,background-color] hover:opacity-95 ${FOCUS} ${busy ? "cursor-not-allowed opacity-60" : ""}`}
              >
                {busy && <Spinner />}
                {t("planning.storyboard.saveAggregate")}
              </button>
            </div>
          )}
        </div>
      )}

      {/* The workspace door — the draft's foot, the shell's own route. */}
      <Link
        to="/novels/$novelId"
        params={{ novelId }}
        className={`flex w-full items-center justify-center gap-2 rounded-[var(--radius-control)] bg-primary py-2 text-label font-semibold text-primary-foreground shadow-card transition-[opacity,background-color] hover:opacity-95 ${FOCUS}`}
      >
        <Icon name="editNote" size={16} /> {t("planning.storyboard.openWorkspace")}
      </Link>

      {/* The dialogs — one lead at a time. */}
      {linkSceneRowId !== null && (
        <LinkDialog
          titleKey="planning.storyboard.linkSceneTitle"
          emptyKey="planning.storyboard.linkEmpty"
          options={unplannedScenes.map((scene) => ({
            id: scene.id,
            label:
              scene.title.trim() === "" ? t("planning.storyboard.untitledScene") : scene.title,
          }))}
          onPick={(sceneId) => setRowSceneId(linkSceneRowId, sceneId)}
          onClose={closeLinkDialogs}
          openerId={`drill-link-scene-${linkSceneRowId}`}
          returnFocusId={() => `drill-scene-${linkSceneRowId}-edit`}
        />
      )}
      {linkPlanSceneId !== null && (
        <LinkDialog
          titleKey="planning.storyboard.linkPlanTitle"
          emptyKey="planning.storyboard.linkEmpty"
          options={plannedOnlyRows.map(({ scene }) => ({
            id: scene.id,
            label: displayTitleOf(scene),
          }))}
          onPick={(planId) => setRowSceneId(planId, linkPlanSceneId)}
          onClose={closeLinkDialogs}
          openerId={`drill-link-plan-${linkPlanSceneId}`}
          returnFocusId={(pickedId) =>
            pickedId !== null
              ? `drill-scene-${pickedId}-edit`
              : `drill-link-plan-${linkPlanSceneId}`
          }
        />
      )}
      {editIndex !== null && rows[editIndex] !== undefined && (
        <SceneEditDialog
          scene={rows[editIndex]}
          titleLocked={rows[editIndex].scene_id !== null}
          {...(editManuscriptTitle !== undefined ? { manuscriptTitle: editManuscriptTitle } : {})}
          openerId={`drill-scene-${rows[editIndex].id}-edit`}
          onClose={() => setEditIndex(null)}
          onApply={(fields) => {
            const standing = beginDraft();
            setDraft(standing.map((scene, at) => (at === editIndex ? { ...scene, ...fields } : scene)));
          }}
        />
      )}
      {removeIndex !== null && rows[removeIndex] !== undefined && (
        <RemoveSceneDialog
          scene={rows[removeIndex]}
          {...(removeManuscriptTitle !== undefined ? { manuscriptTitle: removeManuscriptTitle } : {})}
          openerId={`drill-scene-${rows[removeIndex].id}-remove`}
          onCancel={() => setRemoveIndex(null)}
          onRemoved={() => {
            const standing = beginDraft();
            setDraft(standing.filter((_, at) => at !== removeIndex));
            setRemoveIndex(null);
          }}
        />
      )}
    </aside>
  );
}
