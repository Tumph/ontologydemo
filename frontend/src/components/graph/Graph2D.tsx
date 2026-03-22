/**
 * Graph2D component.
 *
 * Renders the narrative knowledge graph as a 2D force-directed graph using
 * `react-force-graph-2d` (which wraps D3.js under the hood).
 *
 * Responsibilities:
 *  - Reads filteredNodes and filteredEdges from the graph store
 *  - Maps EntityType to a colour palette for nodes
 *  - Renders edge labels on hover
 *  - Fires selectNode / selectEdge store actions on click events
 *  - Exposes a ref-based `zoomToFit()` and `focusNode()` API via
 *    React.forwardRef for use by parent layout components
 */

import type { FC } from 'react'
import { useGraphStore } from '@/stores/graphStore'

interface Graph2DProps {
  width?: number
  height?: number
}

const Graph2D: FC<Graph2DProps> = ({ width: _width, height: _height }) => {
  const filteredNodes = useGraphStore((s) => s.filteredNodes)
  const filteredEdges = useGraphStore((s) => s.filteredEdges)

  // TODO: wire up react-force-graph-2d with node/edge colour maps,
  //       click handlers, label rendering, and zoom controls

  return (
    <div className="graph-2d">
      <p>2D graph — {filteredNodes.length} nodes, {filteredEdges.length} edges</p>
    </div>
  )
}

export default Graph2D
