/** Store barrel — import all Zustand stores from here. */
export { useNovelStore, selectNovelList, selectActiveNovel } from './novelStore'
export type { ProgressLogEntry } from './novelStore'

export {
  useGraphStore,
  selectSelectedNode,
  selectSelectedEdge,
} from './graphStore'
export type { ViewMode, GraphFilters } from './graphStore'

export { useSparqlStore, selectHasResult } from './sparqlStore'

export { useToastStore, toast } from './toastStore'
export type { Toast, ToastSeverity } from './toastStore'
