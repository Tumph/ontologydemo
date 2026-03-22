/**
 * ExploreSidebar  (default export)
 *
 * Collapsible right-hand panel inside the explore view.
 * Renders whichever detail panel is contextually appropriate:
 *
 *   selectedNodeId set → <NodeDetail />
 *   selectedEdgeId set → <EdgeDetail />
 *   nothing selected   → <FilterPanel />
 *
 * Stores: graphStore (selectedNodeId, selectedEdgeId)
 *
 * Props:
 *   novelId — the currently open novel ID (passed from ExploreLayout)
 */

import { useGraphStore } from '@/stores'
import FilterPanel from '@/components/graph/FilterPanel'
import NodeDetail from '@/components/graph/NodeDetail'
import EdgeDetail from '@/components/graph/EdgeDetail'

interface ExploreSidebarProps {
  novelId?: string
}

export default function ExploreSidebar({ novelId: _novelId }: ExploreSidebarProps) {
  const selectedNodeId = useGraphStore((s) => s.selectedNodeId)
  const selectedEdgeId = useGraphStore((s) => s.selectedEdgeId)

  return (
    <div
      style={{
        display: 'flex',
        flexDirection: 'column',
        height: '100%',
        padding: '1rem',
        gap: '0.75rem',
      }}
    >
      {selectedNodeId ? (
        <NodeDetail />
      ) : selectedEdgeId ? (
        <EdgeDetail />
      ) : (
        <FilterPanel />
      )}
    </div>
  )
}
