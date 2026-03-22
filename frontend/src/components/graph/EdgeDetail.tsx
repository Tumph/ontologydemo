/**
 * EdgeDetail
 *
 * Right-hand detail panel for a selected graph edge. Shows:
 *   - Relationship type (human-readable) with color
 *   - Source node → Target node, both clickable (navigate to that node)
 *   - Edge weight
 *   - Metadata key-value table (chapter, confidence, etc.)
 *   - Close button (clears selection and collapses panel)
 *
 * Stores: graphStore (selectedEdgeId, graphData, selectNode, selectEdge,
 *                     setDetailPanelOpen)
 */

import { useGraphStore, selectSelectedEdge } from '@/stores'
import type { GraphNode } from '@/types/graph'
import { NODE_GROUP_COLORS, OBJECT_PROPERTY_LABELS } from '@/types/enums'
import type { OntologyNodeGroup, ObjectPropertyName } from '@/types/enums'

// ── Edge color by type (matches graphConstants) ───────────────────────────────

const EDGE_COLORS: Record<string, string> = {
  participatesIn:      '#6e7681',
  hasEventParticipant: '#6e7681',
  causes:              '#f97316',
  precedes:            '#8b949e',
  follows:             '#8b949e',
  occursAt:            '#4ade80',
  hasLocation:         '#4ade80',
  isLocatedIn:         '#4ade80',
  relatedTo:           '#818cf8',
  evolvesFrom:         '#818cf8',
  embodies:            '#c084fc',
  relatesToConcept:    '#c084fc',
}

function edgeColor(type: string): string {
  return EDGE_COLORS[type] ?? '#484f58'
}

function edgeLabel(type: string): string {
  return OBJECT_PROPERTY_LABELS[type as ObjectPropertyName]
    ?? type.replace(/([A-Z])/g, ' $1').trim().toLowerCase()
}

// ── Node link button ──────────────────────────────────────────────────────────

function NodeLink({
  nodeId, allNodes, onSelect,
}: {
  nodeId: string; allNodes: GraphNode[]; onSelect: (id: string) => void
}) {
  const node  = allNodes.find((n) => n.id === nodeId)
  const color = NODE_GROUP_COLORS[(node?.group as OntologyNodeGroup) ?? 'Event'] ?? '#8b949e'
  return (
    <button
      onClick={() => onSelect(nodeId)}
      style={{
        display: 'inline-flex', alignItems: 'center', gap: '0.3rem',
        background: 'none', border: 'none', padding: '0.25rem 0',
        color, cursor: 'pointer', fontSize: '0.875rem',
        textAlign: 'left', transition: 'opacity 120ms',
        maxWidth: '100%',
      }}
      onMouseEnter={(e) => { (e.currentTarget as HTMLButtonElement).style.opacity = '0.75' }}
      onMouseLeave={(e) => { (e.currentTarget as HTMLButtonElement).style.opacity = '1' }}
    >
      <span style={{
        width: '7px', height: '7px', borderRadius: '50%',
        background: color, flexShrink: 0,
      }} />
      <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
        {node?.label ?? nodeId}
      </span>
    </button>
  )
}

// ── Main export ───────────────────────────────────────────────────────────────

export default function EdgeDetail() {
  const edge           = useGraphStore(selectSelectedEdge)
  const graphData      = useGraphStore((s) => s.graphData)
  const selectNode     = useGraphStore((s) => s.selectNode)
  const selectEdge     = useGraphStore((s) => s.selectEdge)
  const setDetailPanel = useGraphStore((s) => s.setDetailPanelOpen)

  if (!edge) return null

  const allNodes = graphData?.nodes ?? []
  const color    = edgeColor(edge.type)
  const label    = edgeLabel(edge.type)

  // Metadata keys to display (skip empty/null values)
  const metaEntries = Object.entries(edge.metadata ?? {}).filter(
    ([, v]) => v != null && v !== '',
  )

  return (
    <div style={{ padding: '1rem', fontSize: '0.8125rem', color: 'var(--color-text-primary)' }}>

      {/* ── Header ────────────────────────────────────────────────────────── */}
      <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: '0.5rem', marginBottom: '0.875rem' }}>
        <div>
          <h2 style={{
            margin: '0 0 0.375rem',
            fontSize: '0.9375rem', fontWeight: 600,
            color: 'var(--color-text-primary)',
          }}>
            Edge
          </h2>
          {/* Type badge */}
          <span style={{
            display: 'inline-block', padding: '0.15rem 0.5rem',
            borderRadius: '9999px', fontSize: '0.6875rem', fontWeight: 600,
            background: color + '22', color, border: `1px solid ${color}55`,
          }}>
            {label}
          </span>
        </div>

        {/* Close */}
        <button
          onClick={() => {
            selectEdge(null)
            setDetailPanel(false)
          }}
          title="Close panel"
          style={{
            flexShrink: 0, width: '1.75rem', height: '1.75rem',
            display: 'flex', alignItems: 'center', justifyContent: 'center',
            background: 'transparent', border: '1px solid var(--color-border)',
            borderRadius: '0.375rem', cursor: 'pointer',
            color: 'var(--color-text-muted)', fontSize: '1rem',
            transition: 'color 150ms, border-color 150ms',
          }}
          onMouseEnter={(e) => {
            ;(e.currentTarget as HTMLButtonElement).style.color = 'var(--color-text-primary)'
          }}
          onMouseLeave={(e) => {
            ;(e.currentTarget as HTMLButtonElement).style.color = 'var(--color-text-muted)'
          }}
        >
          ×
        </button>
      </div>

      {/* ── Source → Target ───────────────────────────────────────────────── */}
      <div style={{
        padding: '0.625rem 0.75rem',
        background: 'var(--color-bg-elevated)',
        border: '1px solid var(--color-border-subtle)',
        borderRadius: '0.5rem',
        marginBottom: '0.875rem',
      }}>
        <NodeLink nodeId={edge.source} allNodes={allNodes} onSelect={selectNode} />

        {/* Arrow */}
        <div style={{
          display: 'flex', alignItems: 'center', gap: '0.5rem',
          padding: '0.125rem 0 0.125rem 0.75rem',
          color: 'var(--color-text-muted)', fontSize: '0.75rem',
        }}>
          <div style={{
            width: '1px', height: '24px',
            background: `linear-gradient(to bottom, ${color}88, ${color}22)`,
          }} />
          <span style={{ color }}>{label}</span>
          <span style={{ marginLeft: 'auto', fontSize: '0.6875rem', color: 'var(--color-text-muted)' }}>
            w={edge.weight?.toFixed(2) ?? '—'}
          </span>
        </div>

        <NodeLink nodeId={edge.target} allNodes={allNodes} onSelect={selectNode} />
      </div>

      {/* ── Metadata ──────────────────────────────────────────────────────── */}
      {metaEntries.length > 0 && (
        <>
          <div style={{
            fontSize: '0.625rem', fontWeight: 600, letterSpacing: '0.09em',
            color: 'var(--color-text-muted)', textTransform: 'uppercase',
            marginBottom: '0.375rem',
          }}>
            Metadata
          </div>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.75rem' }}>
            <tbody>
              {metaEntries.map(([k, v]) => (
                <tr key={k}>
                  <td style={{
                    padding: '0.25rem 0.75rem 0.25rem 0',
                    color: 'var(--color-text-muted)', verticalAlign: 'top',
                    whiteSpace: 'nowrap',
                  }}>
                    {k.replace(/_/g, ' ')}
                  </td>
                  <td style={{
                    padding: '0.25rem 0',
                    color: 'var(--color-text-secondary)', wordBreak: 'break-word',
                  }}>
                    {Array.isArray(v) ? (v as unknown[]).join(', ') : String(v)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </div>
  )
}
