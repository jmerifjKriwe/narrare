/**
 * The shell query hub: every capability read/write hook the shell shares,
 * composed from the per-domain query modules (core, settings, novels,
 * knowledge, invalidation, assistant). This facade re-exports them, so
 * existing `@shell/lib/query` import paths stand.
 */

export { queryClient, refused } from "./queryCore";
export {
  useSettings,
  useSettingsQuery,
  useTheme,
  settingsReadRow,
  settingsRow,
  restoreLocaleSnapshot,
  themeStateVersion,
} from "./settingsQueries";
export type { SettingsPayload, SettingsReadRow, SettingsRow } from "./settingsQueries";
export {
  activeChapterFallback,
  activeNovelFallback,
  useChaptersQuery,
  useNovelQuery,
  useNovelsQuery,
} from "./novelQueries";
export {
  sameNovelPlaceholder,
  searchCorpus,
  useDocumentsQuery,
  useEntitiesQuery,
  useFindingsQuery,
  useNovelRelationsQuery,
} from "./knowledgeQueries";
export type { EntityFilters } from "./knowledgeQueries";
export {
  chapterScenesKey,
  invalidateChapterScenes,
  invalidateManuscriptPlanningReads,
  invalidateNovelShelf,
} from "./queryInvalidation";
export {
  useAssistantSessionQuery,
  useAssistantSessionsQuery,
  useAssistantTurn,
  useCloseAssistantSession,
  useOpenAssistantSession,
} from "./assistantQueries";
