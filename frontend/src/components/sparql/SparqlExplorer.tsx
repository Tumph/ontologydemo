/**
 * SparqlExplorer component.
 *
 * A developer-facing panel for running ad-hoc SPARQL SELECT queries against
 * the narrative knowledge graph.
 *
 * Layout:
 *  ┌────────────────────────────────────┐
 *  │  Prefix header (read-only)         │
 *  │  Query editor  (textarea / monaco) │
 *  │  [Run Query]  [Clear]  [Examples]  │
 *  ├────────────────────────────────────┤
 *  │  Results table                     │
 *  │    columns: query variable names   │
 *  │    rows: binding values            │
 *  └────────────────────────────────────┘
 *
 * Uses:
 *  - useSparqlQuery()    mutation hook
 *  - useSparqlPrefixes() to populate the header
 *  - useNovelStore       to default novel_id scope
 */

import type { FC } from 'react'

const SparqlExplorer: FC = () => {
  // TODO: implement prefix display, controlled textarea, run/clear buttons,
  //       results table with column headers, and row count display

  return (
    <div className="sparql-explorer">
      <p>SPARQL Explorer — not yet implemented</p>
    </div>
  )
}

export default SparqlExplorer
