/**
 * SparqlView  /explore/:novelId/sparql
 *
 * Full-panel SPARQL explorer. Left column: query library picker. Centre: text
 * editor. Right / below: results table.
 *
 * Contains:
 *   - QueryLibrary  — named query list (10 built-in queries)
 *   - QueryEditor   — textarea + run button
 *   - QueryResults  — results table / raw JSON toggle
 *
 * Stores: sparqlStore (currentQuery, result, queryLibrary, prefixes)
 *         novelStore  (activeNovelId — used as query scope)
 */

import { useParams } from 'react-router-dom'
import { useSparqlStore } from '@/stores'
import QueryLibrary from '@/components/sparql/QueryLibrary'
import QueryEditor from '@/components/sparql/QueryEditor'
import QueryResults from '@/components/sparql/QueryResults'

export default function SparqlView() {
  const { novelId } = useParams<{ novelId: string }>()
  const setQueryNovelId = useSparqlStore((s) => s.setQueryNovelId)

  // Keep sparqlStore in sync with the current novelId
  if (novelId) setQueryNovelId(novelId)

  return (
    <div
      style={{
        display: 'grid',
        gridTemplateColumns: '16rem 1fr',
        gridTemplateRows: '1fr auto',
        height: '100%',
        overflow: 'hidden',
      }}
    >
      {/* Library column */}
      <div
        style={{
          gridRow: '1 / 3',
          borderRight: '1px solid var(--color-border)',
          overflowY: 'auto',
          background: 'var(--color-bg-surface)',
        }}
      >
        <QueryLibrary />
      </div>

      {/* Editor */}
      <div
        style={{
          overflow: 'hidden',
          borderBottom: '1px solid var(--color-border)',
        }}
      >
        <QueryEditor novelId={novelId ?? null} />
      </div>

      {/* Results */}
      <div style={{ overflow: 'auto' }}>
        <QueryResults />
      </div>
    </div>
  )
}
