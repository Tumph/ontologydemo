/**
 * GraphView  /explore/:novelId/graph
 *
 * Three-column container: filter panel ← → graph canvas ← → detail panel.
 *
 * Both side panels are collapsible via arrow-tab buttons on their inner edges.
 * The center canvas holds both 2D and 3D renderers simultaneously; the inactive
 * one is made invisible (opacity 0, pointer-events none) so the active one fades
 * in over 280ms while preserving simulation state across the switch.
 *
 * Collapse behaviour
 *   Left panel  — controlled by graphStore.sidebarOpen (Header toggle also works)
 *   Right panel — controlled by graphStore.detailPanelOpen (auto-opens on selection)
 *
 * Stores: graphStore (viewMode, sidebarOpen, detailPanelOpen, selectedNodeId,
 *                     selectedEdgeId)
 */

import { useGraphStore } from '@/stores'
import Graph2DCanvas  from '@/components/graph/Graph2DCanvas'
import Graph3DCanvas  from '@/components/graph/Graph3DCanvas'
import GraphControls  from '@/components/graph/GraphControls'
import FilterPanel    from '@/components/graph/FilterPanel'
import NodeDetail     from '@/components/graph/NodeDetail'
import EdgeDetail     from '@/components/graph/EdgeDetail'

const FILTER_W = '17rem'
const DETAIL_W = '22rem'

// ── Small collapse-tab button ─────────────────────────────────────────────────

function CollapseTab({
  direction,
  open,
  onToggle,
  title,
}: {
  direction: 'left' | 'right'
  open: boolean
  onToggle: () => void
  title: string
}) {
  const pointsRight = direction === 'right' ? open : !open
  return (
    <button
      onClick={onToggle}
      title={title}
      style={{
        position: 'absolute',
        top: '50%',
        [direction === 'left' ? 'right' : 'left']: 0,
        transform: 'translateY(-50%)',
        zIndex: 10,
        width: '14px',
        height: '48px',
        background: 'var(--color-bg-elevated)',
        border: '1px solid var(--color-border)',
        borderRadius: direction === 'left' ? '0 4px 4px 0' : '4px 0 0 4px',
        cursor: 'pointer',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        color: 'var(--color-text-muted)',
        fontSize: '10px',
        padding: 0,
        transition: 'color 150ms, background 150ms',
      }}
      onMouseEnter={(e) => {
        ;(e.currentTarget as HTMLButtonElement).style.color = 'var(--color-text-secondary)'
        ;(e.currentTarget as HTMLButtonElement).style.background = 'var(--color-bg-overlay)'
      }}
      onMouseLeave={(e) => {
        ;(e.currentTarget as HTMLButtonElement).style.color = 'var(--color-text-muted)'
        ;(e.currentTarget as HTMLButtonElement).style.background = 'var(--color-bg-elevated)'
      }}
    >
      {pointsRight ? '›' : '‹'}
    </button>
  )
}

// ── Main component ─────────────────────────────────────────────────────────────

export default function GraphView() {
  const viewMode        = useGraphStore((s) => s.viewMode)
  const sidebarOpen     = useGraphStore((s) => s.sidebarOpen)
  const detailPanelOpen = useGraphStore((s) => s.detailPanelOpen)
  const selectedNodeId  = useGraphStore((s) => s.selectedNodeId)
  const selectedEdgeId  = useGraphStore((s) => s.selectedEdgeId)
  const toggleSidebar      = useGraphStore((s) => s.toggleSidebar)
  const toggleDetailPanel  = useGraphStore((s) => s.toggleDetailPanel)

  const hasSelection = selectedNodeId !== null || selectedEdgeId !== null

  return (
    <div style={{ display: 'flex', height: '100%', overflow: 'hidden' }}>

      {/* ── Left: Filter panel ──────────────────────────────────────────────── */}
      <div
        style={{
          position: 'relative',
          width: sidebarOpen ? FILTER_W : '0',
          flexShrink: 0,
          overflow: 'hidden',
          transition: 'width 220ms ease',
          borderRight: sidebarOpen ? '1px solid var(--color-border)' : 'none',
          background: 'var(--color-bg-surface)',
        }}
      >
        {/* Wrap in a fixed-width inner so content doesn't reflow during animation */}
        <div style={{ width: FILTER_W, height: '100%', overflowY: 'auto' }}>
          <FilterPanel />
        </div>

        {/* Collapse tab on right edge of left panel */}
        <CollapseTab
          direction="left"
          open={sidebarOpen}
          onToggle={toggleSidebar}
          title={sidebarOpen ? 'Collapse filters' : 'Expand filters'}
        />
      </div>

      {/* ── Center: Graph canvas ────────────────────────────────────────────── */}
      <div style={{ flex: 1, position: 'relative', overflow: 'hidden', minWidth: 0 }}>

        {/* 2D canvas — always mounted, fades in when active */}
        <div
          style={{
            position: 'absolute',
            inset: 0,
            opacity: viewMode === '2d' ? 1 : 0,
            pointerEvents: viewMode === '2d' ? 'auto' : 'none',
            transition: 'opacity 280ms ease',
          }}
        >
          <Graph2DCanvas />
        </div>

        {/* 3D canvas — always mounted, fades in when active */}
        <div
          style={{
            position: 'absolute',
            inset: 0,
            opacity: viewMode === '3d' ? 1 : 0,
            pointerEvents: viewMode === '3d' ? 'auto' : 'none',
            transition: 'opacity 280ms ease',
          }}
        >
          <Graph3DCanvas />
        </div>

        {/* Floating controls (zoom, reset, export) */}
        <GraphControls />
      </div>

      {/* ── Right: Detail panel ─────────────────────────────────────────────── */}
      <div
        style={{
          position: 'relative',
          width: detailPanelOpen && hasSelection ? DETAIL_W : '0',
          flexShrink: 0,
          overflow: 'hidden',
          transition: 'width 220ms ease',
          borderLeft: detailPanelOpen && hasSelection ? '1px solid var(--color-border)' : 'none',
          background: 'var(--color-bg-surface)',
        }}
      >
        <div style={{ width: DETAIL_W, height: '100%', overflowY: 'auto' }}>
          {selectedNodeId && <NodeDetail />}
          {selectedEdgeId && !selectedNodeId && <EdgeDetail />}
        </div>

        {/* Collapse tab on left edge of right panel — only shown when selection exists */}
        {hasSelection && (
          <CollapseTab
            direction="right"
            open={detailPanelOpen}
            onToggle={toggleDetailPanel}
            title={detailPanelOpen ? 'Collapse details' : 'Expand details'}
          />
        )}
      </div>
    </div>
  )
}
