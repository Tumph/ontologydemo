/**
 * EntityDetail component.
 *
 * Displays the full attribute set for the currently selected graph node
 * (character, location, object, or theme).
 *
 * Shows:
 *  - Entity name (as heading) and type badge
 *  - Description
 *  - All key-value attributes from `entity.attributes`
 *  - List of connected entities (derived from graph store edges)
 *  - A "Find in graph" button that calls graphStore.selectNode and zooms
 *
 * Reads from: graphStore.selectedNode, graphStore.filteredEdges
 */

import type { FC } from 'react'
import { useGraphStore } from '@/stores/graphStore'

const EntityDetail: FC = () => {
  const selectedNodeId = useGraphStore((s) => s.selectedNodeId)
  const graphData = useGraphStore((s) => s.graphData)

  const selectedNode = selectedNodeId
    ? graphData?.nodes.find((n) => n.id === selectedNodeId) ?? null
    : null

  if (!selectedNode) {
    return (
      <div className="entity-detail entity-detail--empty">
        <p>Select a node to see details.</p>
      </div>
    )
  }

  // TODO: render entity type badge, description, attributes table,
  //       connected entities list derived from filteredEdges

  return (
    <div className="entity-detail">
      <h2>{selectedNode.label}</h2>
      <p>Entity detail — not yet fully implemented</p>
    </div>
  )
}

export default EntityDetail
