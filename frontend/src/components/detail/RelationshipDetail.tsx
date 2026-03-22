/**
 * RelationshipDetail component.
 *
 * Displays the metadata for the currently selected graph edge (relationship).
 *
 * Shows:
 *  - Subject entity name → predicate label → object entity name
 *  - Confidence score
 *  - Chapter reference (if present)
 *  - Source passage (if present)
 *  - Ontology property URI (expandable)
 *
 * Reads from: graphStore.selectedEdge
 */

import type { FC } from 'react'
import { useGraphStore } from '@/stores/graphStore'

const RelationshipDetail: FC = () => {
  const selectedEdgeId = useGraphStore((s) => s.selectedEdgeId)
  const graphData = useGraphStore((s) => s.graphData)

  const selectedEdge = selectedEdgeId
    ? graphData?.edges.find((e) => e.id === selectedEdgeId) ?? null
    : null

  if (!selectedEdge) {
    return (
      <div className="relationship-detail relationship-detail--empty">
        <p>Select an edge to see relationship details.</p>
      </div>
    )
  }

  // TODO: render subject → predicate → object chain, confidence badge,
  //       chapter pill, and optional passage quote

  return (
    <div className="relationship-detail">
      <p>
        {selectedEdge.source} → <strong>{selectedEdge.label}</strong> → {selectedEdge.target}
      </p>
      <p>Relationship detail — not yet fully implemented</p>
    </div>
  )
}

export default RelationshipDetail
