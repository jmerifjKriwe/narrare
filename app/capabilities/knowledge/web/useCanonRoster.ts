/**
 * The canon roster (#922) — the two reads every canon surface composes. The
 * graph and the dossiers each spelled the whole roster: the entities and the
 * relations read, the lists with their `useMemo` identity, the client-side
 * filter, the selected entity with its relations in both directions, and the
 * honest states with their retry. One home now: a next canon surface composes
 * the hook and brings only the text it searches (`matches`), so a fix to the
 * reads or the retry reaches every page at once. The two filters' predicates
 * stay with their pages, and so does each page's own view of the roster — the
 * graph's `typeCounts` and `visibleRelations`, the dossiers'
 * `relationCounts`.
 */
import { useMemo } from "react";

import { useEntitiesQuery, useNovelRelationsQuery } from "@shell/lib/query";

type CanonEntity = NonNullable<ReturnType<typeof useEntitiesQuery>["data"]>[number];
type CanonRelation = NonNullable<ReturnType<typeof useNovelRelationsQuery>["data"]>[number];

/** The text a canon page searches in an entity besides its type. */
export type CanonMatch = (entity: CanonEntity, needle: string) => boolean;

export interface CanonRoster {
  entityList: CanonEntity[];
  relationList: CanonRelation[];
  visible: CanonEntity[];
  selected: CanonEntity | null;
  selectedRelations: CanonRelation[];
  /** The entities read alone is still in flight — the create dialog's roster
   *  gate reads this, not the OR of both reads. */
  entitiesPending: boolean;
  pending: boolean;
  failed: boolean;
  retry: () => void;
}

export function useCanonRoster(
  novelId: string,
  selectedId: string | undefined,
  filter: { activeType: string | null; query: string; matches: CanonMatch },
): CanonRoster {
  const { activeType, query, matches } = filter;
  const entities = useEntitiesQuery(novelId);
  const relations = useNovelRelationsQuery(novelId);

  const entityList = useMemo(() => entities.data ?? [], [entities.data]);
  const relationList = useMemo(() => relations.data ?? [], [relations.data]);

  // --- The client-side filter: the active type AND the page's own text -----
  const needle = query.trim().toLowerCase();
  const visible = useMemo(
    () =>
      entityList.filter(
        (entity) =>
          (activeType === null || entity.type === activeType) &&
          (needle === "" || matches(entity, needle)),
      ),
    [entityList, activeType, needle, matches],
  );

  const selected =
    selectedId !== undefined ? (entityList.find((entity) => entity.id === selectedId) ?? null) : null;
  const selectedRelations = useMemo(
    () =>
      selected === null
        ? []
        : relationList.filter(
            (relation) => relation.from_entity_id === selected.id || relation.to_entity_id === selected.id,
          ),
    [relationList, selected],
  );

  // --- The honest states --------------------------------------------------
  const pending = entities.isPending || relations.isPending;
  const failed = entities.isError || relations.isError;
  function retry() {
    void entities.refetch();
    void relations.refetch();
  }

  return {
    entityList,
    relationList,
    visible,
    selected,
    selectedRelations,
    entitiesPending: entities.isPending,
    pending,
    failed,
    retry,
  };
}
