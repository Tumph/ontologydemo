/**
 * SPARQL Zustand store.
 *
 * Owns all state related to the SPARQL Explorer panel:
 *   - Current query text in the editor
 *   - Query results from the last execution
 *   - Loading / error state for the query execution
 *   - Pre-loaded query library (10 named queries from the backend)
 *   - Query history (most recent 20 queries)
 *
 * The store is populated by useSparql.ts hooks and written to by
 * the QueryEditor, QueryLibrary, and QueryResults components.
 */

import { create } from 'zustand'
import type { SparqlQueryResponse, NamedQuery } from '@/types/api'

// ── Types ─────────────────────────────────────────────────────────────────────

const MAX_HISTORY = 20

const DEFAULT_QUERY = `# Select all entities with their types and labels
SELECT ?entity ?type ?label WHERE {
  ?entity a ?type ;
          rdfs:label ?label .
  FILTER(STRSTARTS(STR(?type), STR(narr:)))
}
ORDER BY ?type ?label
LIMIT 50`

interface SparqlStoreState {
  // Editor state
  currentQuery: string

  // The novel_id scope for the current query (null = first available)
  queryNovelId: string | null

  // Execution state
  isLoading: boolean
  error: string | null
  result: SparqlQueryResponse | null

  // Pre-loaded query library from GET /api/v1/sparql/library
  queryLibrary: NamedQuery[]
  libraryLoaded: boolean

  // Prefixes from GET /api/v1/sparql/prefixes (for editor display)
  prefixes: Record<string, string>

  // Recently executed queries (newest first, max MAX_HISTORY entries)
  queryHistory: string[]

  // Actions
  setCurrentQuery: (query: string) => void
  setQueryNovelId: (novelId: string | null) => void
  setLoading: (loading: boolean) => void
  setError: (error: string | null) => void
  setResult: (result: SparqlQueryResponse | null) => void
  setQueryLibrary: (library: NamedQuery[]) => void
  setPrefixes: (prefixes: Record<string, string>) => void
  loadNamedQuery: (query: NamedQuery) => void
  pushHistory: (query: string) => void
  clearResult: () => void
}

// ── Store ─────────────────────────────────────────────────────────────────────

export const useSparqlStore = create<SparqlStoreState>((set, get) => ({
  currentQuery: DEFAULT_QUERY,
  queryNovelId: null,
  isLoading: false,
  error: null,
  result: null,
  queryLibrary: [],
  libraryLoaded: false,
  prefixes: {},
  queryHistory: [],

  setCurrentQuery(query) {
    set({ currentQuery: query })
  },

  setQueryNovelId(novelId) {
    set({ queryNovelId: novelId })
  },

  setLoading(loading) {
    set({ isLoading: loading })
  },

  setError(error) {
    set({ error })
  },

  setResult(result) {
    set({ result, error: null })
  },

  setQueryLibrary(library) {
    set({ queryLibrary: library, libraryLoaded: true })
  },

  setPrefixes(prefixes) {
    set({ prefixes })
  },

  /**
   * Load a named query into the editor.
   * If the query has parameters, replace them with placeholder comments.
   */
  loadNamedQuery(query) {
    let sparql = query.sparql
    // Replace {param} placeholders with commented prompts so the user sees
    // what needs to be filled in
    for (const param of query.parameters) {
      sparql = sparql.replace(
        new RegExp(`\\{${param}\\}`, 'g'),
        `# TODO: replace with ${param}`,
      )
    }
    set({ currentQuery: sparql })
  },

  pushHistory(query) {
    const trimmed = query.trim()
    if (!trimmed) return
    const prev = get().queryHistory.filter((q) => q !== trimmed)
    set({ queryHistory: [trimmed, ...prev].slice(0, MAX_HISTORY) })
  },

  clearResult() {
    set({ result: null, error: null })
  },
}))

// ── Selectors ─────────────────────────────────────────────────────────────────

export const selectHasResult = (s: SparqlStoreState): boolean =>
  s.result !== null && s.result.row_count > 0
