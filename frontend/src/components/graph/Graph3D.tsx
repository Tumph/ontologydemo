/**
 * Graph3D component.
 *
 * Renders the narrative knowledge graph as a 3D force-directed graph using
 * `react-force-graph-3d` (which wraps three.js and 3d-force-graph).
 *
 * Responsibilities:
 *  - Reads filteredNodes and filteredEdges from the graph store
 *  - Maps EntityType to sphere materials/colours
 *  - Renders edge labels as sprites
 *  - Fires selectNode / selectEdge on click
 *  - Supports orbit controls and auto-rotation toggle
 */

import type { FC } from 'react'
import { useGraphStore } from '@/stores/graphStore'

interface Graph3DProps {
  width?: number
  height?: number
  autoRotate?: boolean
}

const Graph3D: FC<Graph3DProps> = ({ width: _width, height: _height, autoRotate: _autoRotate }) => {
  const filteredNodes = useGraphStore((s) => s.filteredNodes)
  const filteredEdges = useGraphStore((s) => s.filteredEdges)

  // TODO: wire up react-force-graph-3d with node sphere materials,
  //       edge sprites, orbit controls, and bloom post-processing

  return (
    <div className="graph-3d">
      <p>3D graph — {filteredNodes.length} nodes, {filteredEdges.length} edges</p>
    </div>
  )
}

export default Graph3D
