/**
 * The Lore & Graph dock face (#870) — the writing workspace's second dock
 * tab, drawn by the corrected draft (`workspace-scene-centric`): a
 * mini-graph card (selected entity centred, its neighbours, "Graph
 * öffnen") over a context-sources card. The face reads the canon through
 * the shell's query seam (entities + the novel's whole edge set — the
 * relations filter client-side to the centre's own; no other capability is
 * imported, rule 1) and centres the entity the route's `entity` search
 * param names: the URL is the selection's whole truth, the dock
 * discipline's own rule, so a neighbour chip recentres by rewriting the
 * param and the back button walks the centres. No param — or a stale one
 * naming no row — centres the list's first entity.
 *
 * The glance draws the draft's three neighbour seats; the chip list below
 * it carries every neighbour, deduped in relation order, each a door to
 * its own centre. A neighbour the canon no longer holds (a stale edge)
 * lists nothing — there is no name to chip. "Graph öffnen" deep-links to
 * the knowledge graph page with the centre selected (the dock chip's own
 * pattern); the graph page stays the place for full graph work — this
 * card is an orientation glance, never a second canvas.
 *
 * The context-sources card carries the scene's attached passages
 * (#1312): chips with the document title and a truncated excerpt, the
 * budget-overflow hint when the server marks a passage excluded, a
 * picker (library search or document browse) and a detach confirm that
 * removes only the link. The target is the route's scene search param —
 * the graph's entity focus never retargets attachments, and with no
 * scene param the door stands disabled over the target-unavailable
 * state; no query fires and no chip or count is invented.
 */
import { useNavigate, useParams, useSearch } from "@tanstack/react-router";
import { useId, useMemo, useState } from "react";

import type { Entity, ScenePassage } from "@shell/lib/api/client";
import { useTranslation } from "@shell/lib/i18n";
import { useChaptersQuery, useEntitiesQuery, useNovelRelationsQuery } from "@shell/lib/query";
import { useScenePassagesQuery } from "./writingQuery";
import { FOCUS } from "@shell/ui/card";
import { Icon } from "@shell/ui/icons";

import { DetachPassageDialog, PassagePickerDialog, passageExcerpt } from "./passageDialogs";
import {
  orderedSceneEntries,
  sceneCodeNumbers,
  scenesByChapterFrom,
  useChapterScenes,
} from "./workspace";

const LORE_PATH = "/novels/$novelId/lore";
const GRAPH_PATH = "/novels/$novelId/knowledge/graph";

/** The draft glance's seats: the centre on (130, 88) of the 260×180 box,
 *  three neighbours at the seats the corrected draft verified (labels
 *  clear of every edge in both faces). */
const CENTRE = { x: 130, y: 88 } as const;
const NEIGHBOUR_SLOTS = [
  { x: 74, y: 34, labelY: 18, maxLabelWidth: 108 },
  { x: 186, y: 34, labelY: 18, maxLabelWidth: 108 },
  { x: 216, y: 88, labelY: 64, maxLabelWidth: 86 },
] as const;

/** Per-seat label budgets, derived from the seat geometry in the 260-wide
 * box: the top seats centre 112 units apart (x=74 and x=186), so their
 * labels bind each other before the viewport — 108 wide spans 20–128 and
 * 132–240, a 4-unit gap at the midpoint x=130, and the bands (y≈8–21)
 * sit above their edges' ends (y=34). The east label's band (y≈54–66)
 * crosses the NE edge, which reaches x≈165 there; an 86-wide label
 * centred at 216 spans 173–259 — clear of that edge and inside the box.
 * Whether a label squeezes is decided by its estimated rendered width,
 * not its character count: at the neighbours' 10.5px a wide glyph (W, M,
 * @, %, …) prices at 10 units, an uppercase letter at 7.8, a space at 3.5
 * and any other glyph at 6.5 (the graph page budgets 6.2 for an average
 * glyph; wide glyphs run near or above 10 and capitals ≈7.5–8, so twelve
 * W's — and thirteen capitals — price past the east budget).
 * A label whose estimate fits its seat stands natural, byte-identical;
 * past the budget it squeezes to the seat width, string intact. */
function glanceLabel(name: string): string {
  return name.length <= 18 ? name : `${name.slice(0, 17)}…`;
}

const WIDE_GLYPHS = new Set(["W", "M", "@", "%", "…"]);

/** Uppercase letters (A–Z, ÄÖÜ) beyond the wide set (W/M price above):
 *  at these sizes they run ≈7.5–8 units where an average glyph budgets
 *  6.2 — an all-caps label priced at the average underestimates and
 *  escapes its seat (thirteen capitals estimated 84.5 against a real
 *  ≈98 at the east seat), so capitals price at their own tier. */
function isUppercaseGlyph(glyph: string): boolean {
  return (glyph >= "A" && glyph <= "Z") || glyph === "Ä" || glyph === "Ö" || glyph === "Ü";
}

/** A label's estimated rendered width under per-glyph factors (wide /
 *  uppercase / other / space), at the seat's font size. */
function estimatedWidth(
  label: string,
  wideGlyph: number,
  uppercaseGlyph: number,
  otherGlyph: number,
  space: number,
): number {
  let width = 0;
  for (const glyph of label) {
    width +=
      glyph === " "
        ? space
        : WIDE_GLYPHS.has(glyph)
          ? wideGlyph
          : isUppercaseGlyph(glyph)
            ? uppercaseGlyph
            : otherGlyph;
  }
  return width;
}

/** The centre label's clamp: the plate is 140 wide (x 60–200). A label
 *  whose estimated width fits 132 stands natural — the draft's own centre
 *  name ("Forschungsstation 7", estimated ≈127 at 11px semibold factors:
 *  wide 10.5, uppercase 8.2 — the neighbours' 7.8 scaled by 11/10.5 —
 *  other 6.8, space 3.5) — past the budget it squeezes to 132 (inside the
 *  plate with margin), and past 22 characters the glance truncates (the
 *  svg's aria-label carries the full name). */
const CENTRE_LABEL_MAX_LENGTH = 22;
const CENTRE_LABEL_MAX_WIDTH = 132;

function centreGlanceLabel(name: string): string {
  return name.length <= CENTRE_LABEL_MAX_LENGTH
    ? name
    : `${name.slice(0, CENTRE_LABEL_MAX_LENGTH - 1)}…`;
}

/** The outage card — the knowledge dock's own shape, in this face's words:
 *  the read failed, the retry asks again. */
function OutageFace({ message, onRetry }: { message: string; onRetry: () => void }) {
  const t = useTranslation();
  return (
    <div
      role="alert"
      className="space-y-1.5 rounded-[var(--radius-control)] border border-danger/40 bg-panel p-3 text-center"
    >
      <p className="text-meta text-danger">{message}</p>
      <button
        type="button"
        onClick={onRetry}
        className={`rounded-[var(--radius-sm)] border border-border bg-surface-container-low px-2.5 py-1 text-eyebrow font-medium text-foreground transition-colors hover:bg-surface-container ${FOCUS}`}
      >
        {t("writing.loreDock.retry")}
      </button>
    </div>
  );
}

export function LoreGraphDock() {
  const t = useTranslation();
  const navigate = useNavigate();
  // The novel is the workspace route's own param — the dock reads the book
  // it stands beside, never a parsed pathname (the knowledge dock's rule).
  const { novelId } = useParams({ from: "/novels/$novelId" });
  const { entity: selectedId, scene: sceneId } = useSearch({ from: LORE_PATH });
  const entities = useEntitiesQuery(novelId);
  const relations = useNovelRelationsQuery(novelId);
  const passages = useScenePassagesQuery(sceneId);
  const passageList = passages.data ?? [];
  // #1312 honest states: only a missing scene param or a 404 list (a
  // scene the server no longer holds) names the target unavailable. Any
  // other failure is an outage with a retry — never a claim about the
  // target — and while the ask is pending the card shows loading, not
  // the empty-scene placeholder.
  const passageErrorStatus = (passages.error as { status?: number } | null)?.status;
  const targetUnavailable = sceneId === undefined || passageErrorStatus === 404;
  const passagesFailed = passages.isError && !targetUnavailable;
  const [pickerOpen, setPickerOpen] = useState(false);
  const [detachTarget, setDetachTarget] = useState<ScenePassage | null>(null);
  const attachOpenerId = useId();
  const detachOpenerBase = useId();
  // The target scene's written-out label for the detach confirm
  // (#1312 fix round): resolved through the chapters/scenes reads the
  // workspace already caches, only asked while a detach stands. The
  // fallback speaks only when those reads have not answered — the raw
  // scene id never reaches dialog copy.
  const chapters = useChaptersQuery(novelId);
  const chapterScenes = useChapterScenes(
    detachTarget !== null ? (chapters.data ?? []) : [],
  );
  const targetEntry = orderedSceneEntries(
    chapters.data ?? [],
    scenesByChapterFrom(chapters.data ?? [], chapterScenes),
  ).find((entry) => entry.scene.id === sceneId);
  const targetCodes = targetEntry !== undefined ? sceneCodeNumbers(targetEntry) : null;
  const sceneLabel =
    targetCodes !== null
      ? t("writing.workspace.sceneCode", targetCodes) +
        " · " +
        t("writing.workspace.tree.chapterLabel", { number: targetCodes.chapter }) +
        ", " +
        t("writing.workspace.tree.sceneWord", { number: targetCodes.scene })
      : t("writing.loreDock.passageDetachSceneFallback");

  const entityList = entities.data ?? [];
  const centre: Entity | undefined = useMemo(() => {
    const byId = new Map(entityList.map((entity) => [entity.id, entity]));
    return (selectedId !== undefined ? byId.get(selectedId) : undefined) ?? entityList[0];
  }, [entityList, selectedId]);

  // The centre's own neighbourhood: the far end of every edge touching it,
  // oldest first, each neighbour once; a self-loop is the centre itself
  // and a stale edge's missing end names nothing.
  const neighbours: Entity[] = useMemo(() => {
    if (centre === undefined) return [];
    const byId = new Map(entityList.map((entity) => [entity.id, entity]));
    const seen = new Set<string>();
    const found: Entity[] = [];
    for (const relation of relations.data ?? []) {
      const otherId =
        relation.from_entity_id === centre.id
          ? relation.to_entity_id
          : relation.to_entity_id === centre.id
            ? relation.from_entity_id
            : null;
      if (otherId === null || otherId === centre.id || seen.has(otherId)) continue;
      const neighbour = byId.get(otherId);
      if (neighbour === undefined) continue;
      seen.add(otherId);
      found.push(neighbour);
    }
    return found;
  }, [centre, entityList, relations.data]);

  const drawn = neighbours.slice(0, NEIGHBOUR_SLOTS.length);
  const pending = entities.isPending || relations.isPending;
  const failed = entities.isError || relations.isError;

  return (
    <div className="space-y-3">
      {/* The mini-graph card — the draft's glance: the centred entity on
          its plate, its neighbours at the verified seats, the graph door
          beneath. */}
      <section
        data-testid="lore-graph"
        aria-label={t("writing.loreDock.title")}
        className="space-y-3 rounded-[var(--radius-control)] border border-border bg-panel p-3 shadow-card"
      >
        <span className="block text-meta font-semibold text-foreground">
          {t("writing.loreDock.title")}
        </span>
        {pending ? (
          <p role="status" className="py-1 text-center text-meta text-muted">
            {t("writing.loreDock.loading")}
          </p>
        ) : failed ? (
          <OutageFace
            message={t("writing.loreDock.failed")}
            onRetry={() => {
              void entities.refetch();
              void relations.refetch();
            }}
          />
        ) : centre === undefined ? (
          <div
            data-testid="lore-empty"
            className="space-y-1 rounded-[var(--radius-control)] border border-border bg-panel py-4 text-center"
          >
            <span className="inline-block text-muted">
              <Icon name="knowledge" size={20} />
            </span>
            <p className="text-meta font-medium text-muted">{t("writing.loreDock.empty")}</p>
            <p className="px-3 text-eyebrow text-muted">{t("writing.loreDock.emptyNote")}</p>
          </div>
        ) : (
          <>
            <div className="overflow-hidden rounded-[var(--radius-sm)] border border-border bg-surface-container-low">
              <svg
                viewBox="0 0 260 180"
                className="block h-auto w-full"
                role="img"
                aria-label={centre.name}
              >
                {drawn.map((neighbour, index) => {
                  const slot = NEIGHBOUR_SLOTS[index];
                  if (slot === undefined) return null;
                  return (
                    <line
                      key={neighbour.id}
                      x1={CENTRE.x}
                      y1={CENTRE.y}
                      x2={slot.x}
                      y2={slot.y}
                      strokeWidth={1.5}
                      className="stroke-border"
                    />
                  );
                })}
                {drawn.map((neighbour, index) => {
                  const slot = NEIGHBOUR_SLOTS[index];
                  if (slot === undefined) return null;
                  return (
                    <circle
                      key={neighbour.id}
                      cx={slot.x}
                      cy={slot.y}
                      r={8}
                      strokeWidth={1.5}
                      className="fill-surface-container-lowest stroke-muted"
                    />
                  );
                })}
                <circle
                  cx={CENTRE.x}
                  cy={CENTRE.y}
                  r={12}
                  strokeWidth={2}
                  className="fill-primary stroke-primary"
                />
                {drawn.map((neighbour, index) => {
                  const slot = NEIGHBOUR_SLOTS[index];
                  if (slot === undefined) return null;
                  const label = glanceLabel(neighbour.name);
                  const shrink = estimatedWidth(label, 10, 7.8, 6.5, 3.5) > slot.maxLabelWidth;
                  return (
                    <text
                      key={neighbour.id}
                      x={slot.x}
                      y={slot.labelY}
                      fontSize={10.5}
                      fontWeight={500}
                      textAnchor="middle"
                      className="fill-foreground"
                      {...(shrink
                        ? { textLength: slot.maxLabelWidth, lengthAdjust: "spacingAndGlyphs" as const }
                        : {})}
                    >
                      {label}
                    </text>
                  );
                })}
                {/* The solid plate under the centre label — the draft's
                    clearance, so the label never sits on an edge ink. */}
                <rect x={60} y={104} width={140} height={18} className="fill-surface-container-low" />
                <text
                  x={CENTRE.x}
                  y={118}
                  fontSize={11}
                  fontWeight={600}
                  textAnchor="middle"
                  className="fill-primary"
                  {...(estimatedWidth(centreGlanceLabel(centre.name), 10.5, 8.2, 6.8, 3.5) >
                  CENTRE_LABEL_MAX_WIDTH
                    ? { textLength: CENTRE_LABEL_MAX_WIDTH, lengthAdjust: "spacingAndGlyphs" as const }
                    : {})}
                >
                  {centreGlanceLabel(centre.name)}
                </text>
              </svg>
            </div>
            {neighbours.length > 0 ? (
              <ul aria-label={t("writing.loreDock.neighbours")} className="flex flex-wrap gap-1.5">
                {neighbours.map((neighbour) => (
                  <li key={neighbour.id} className="min-w-0 max-w-full">
                    <button
                      type="button"
                      data-testid="lore-neighbour-chip"
                      aria-label={neighbour.name}
                      title={neighbour.name}
                      onClick={() =>
                        void navigate({
                          to: LORE_PATH,
                          params: { novelId },
                          search: (prev) => ({ ...prev, entity: neighbour.id }),
                        })
                      }
                      className={`flex min-w-0 max-w-full items-center rounded-full bg-surface-container-high px-2 py-0.5 text-eyebrow transition-colors hover:bg-surface-container-highest ${FOCUS}`}
                    >
                      <span className="min-w-0 truncate font-medium text-foreground">
                        {neighbour.name}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-meta text-muted">{t("writing.loreDock.noRelations")}</p>
            )}
          </>
        )}
        <button
          type="button"
          disabled={pending || failed}
          onClick={() =>
            void navigate({
              to: GRAPH_PATH,
              params: { novelId },
              search: centre !== undefined ? { entity: centre.id } : {},
            })
          }
          className={`flex w-full items-center justify-center gap-1.5 rounded-[var(--radius-sm)] border border-border bg-surface-container-low px-2 py-1.5 text-meta font-medium text-foreground transition-colors hover:bg-surface-container disabled:cursor-not-allowed disabled:opacity-60 ${FOCUS}`}
        >
          <span>{t("writing.loreDock.openGraph")}</span>
          <Icon name="openInNew" size={15} />
        </button>
      </section>

      {/* The context-sources card (#1312): the scene's attached passages
          as chips under the attach door. The target is the route's scene
          param alone — the graph's entity focus never retargets it. With
          no scene param, or a 404 list, the card stands in its
          target-unavailable state with the door disabled; any other
          list failure stands in the outage face with its retry; while
          the list is pending the loading line stands; with a scene and
          no passages the neutral placeholder stands and no chip is
          invented. A passage the budget packing excludes stays
          chipped and the overflow hint says so openly. */}
      <section
        data-testid="lore-contexts"
        aria-label={t("writing.loreDock.contexts")}
        className="space-y-3 rounded-[var(--radius-control)] border border-border bg-panel p-3 shadow-card"
      >
        <span className="block text-meta font-semibold text-foreground">
          {t("writing.loreDock.contexts")}
        </span>
        <button
          type="button"
          id={attachOpenerId}
          disabled={targetUnavailable || passages.isPending || passagesFailed}
          onClick={() => setPickerOpen(true)}
          className={`w-full rounded-[var(--radius-sm)] border border-border bg-surface-container-low px-2 py-1.5 text-meta text-foreground transition-colors hover:bg-surface-container disabled:cursor-not-allowed disabled:opacity-60 ${FOCUS}`}
        >
          {t("writing.loreDock.attachSource")}
        </button>
        {targetUnavailable ? (
          <div className="rounded-[var(--radius-sm)] border border-dashed border-border px-3 py-4 text-center text-meta text-muted">
            {t("writing.loreDock.passageTargetUnavailable")}
          </div>
        ) : passages.isPending ? (
          <p role="status" className="py-1 text-center text-meta text-muted">
            {t("writing.loreDock.loading")}
          </p>
        ) : passagesFailed ? (
          <OutageFace
            message={t("writing.loreDock.passageFailed")}
            onRetry={() => void passages.refetch()}
          />
        ) : passageList.length > 0 ? (
          <ul aria-label={t("writing.loreDock.contexts")} className="flex flex-wrap gap-1.5">
            {passageList.map((passage) => {
              const label = passage.document_title + " — " + passage.text;
              return (
                <li key={passage.id} className="min-w-0 max-w-full">
                  <span
                    data-testid="lore-passage-chip"
                    title={label}
                    className={`inline-flex max-w-full items-center gap-1 rounded-full bg-surface-container-high py-0.5 pl-2 pr-1 text-eyebrow ${passage.included ? "" : "opacity-60"}`}
                  >
                    <span className="min-w-0 truncate font-medium text-foreground">
                      {passage.document_title} — {passageExcerpt(passage.text)}
                    </span>
                    <button
                      type="button"
                      id={detachOpenerBase + "-" + passage.id}
                      data-testid="lore-passage-detach"
                      aria-label={label}
                      onClick={() => setDetachTarget(passage)}
                      className={`flex h-4 w-4 shrink-0 items-center justify-center rounded-full text-muted transition-colors hover:text-foreground ${FOCUS}`}
                    >
                      <Icon name="cross" size={10} />
                    </button>
                  </span>
                </li>
              );
            })}
          </ul>
        ) : (
          <div className="flex items-center justify-center rounded-[var(--radius-sm)] border border-dashed border-border py-6 text-meta text-muted">
            —
          </div>
        )}
        {!targetUnavailable && !passagesFailed && passageList.some((passage) => !passage.included) && (
          <p className="text-eyebrow leading-snug text-muted">
            {t("writing.loreDock.passageOverflowHint")}
          </p>
        )}
        {pickerOpen && sceneId !== undefined && (
          <PassagePickerDialog
            sceneId={sceneId}
            attachedChunkIds={passageList.map((passage) => passage.chunk_id)}
            openerId={attachOpenerId}
            onClose={() => setPickerOpen(false)}
          />
        )}
        {detachTarget !== null && sceneId !== undefined && (
          <DetachPassageDialog
            sceneId={sceneId}
            sceneLabel={sceneLabel}
            passage={detachTarget}
            openerId={detachOpenerBase + "-" + detachTarget.id}
            onClose={() => setDetachTarget(null)}
          />
        )}
      </section>
    </div>
  );
}
