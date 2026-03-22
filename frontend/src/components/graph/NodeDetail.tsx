/**
 * NodeDetail
 *
 * Right-hand detail panel for a selected graph node. Renders different content
 * depending on node.group:
 *
 *   Character   — name, type badge, aliases, description, event list (sorted by
 *                 story_time_order), relationship list with phase labels
 *   Event       — type badge, description, excerpt quote, participants (clickable),
 *                 location (clickable), causal links, theme tags, chapter/phase/
 *                 importance/sentiment metadata
 *   Relationship — type, participants (clickable), description, phase history
 *                  chain via evolvesFrom, sentiment + intensity per phase
 *   Other       — label, type badge, description, properties table
 *
 * Everything clickable calls selectNode to navigate to that entity.
 *
 * Stores: graphStore (selectedNodeId, graphData, filteredEdges, selectNode,
 *                     setDetailPanelOpen)
 */

import { useMemo }       from 'react'
import { useGraphStore } from '@/stores'
import type { GraphNode } from '@/types/graph'
import { NODE_GROUP_COLORS } from '@/types/enums'
import type { OntologyNodeGroup } from '@/types/enums'

// ── Small helpers ─────────────────────────────────────────────────────────────

function prop<T = string>(node: GraphNode, key: string): T | null {
  const v = node.properties?.[key]
  return v == null ? null : (v as T)
}

function propArray(node: GraphNode, key: string): string[] {
  const v = node.properties?.[key]
  return Array.isArray(v) ? (v as string[]) : []
}

// ── Shared sub-components ─────────────────────────────────────────────────────

function TypeBadge({ label, color }: { label: string; color: string }) {
  return (
    <span style={{
      display: 'inline-block',
      padding: '0.15rem 0.5rem',
      borderRadius: '9999px',
      fontSize: '0.6875rem',
      fontWeight: 600,
      background: color + '22',
      color,
      border: `1px solid ${color}55`,
      letterSpacing: '0.02em',
    }}>
      {label}
    </span>
  )
}

function SectionHead({ children }: { children: React.ReactNode }) {
  return (
    <div style={{
      fontSize: '0.625rem', fontWeight: 600, letterSpacing: '0.09em',
      color: 'var(--color-text-muted)', textTransform: 'uppercase',
      marginBottom: '0.375rem',
    }}>
      {children}
    </div>
  )
}

function Divider() {
  return <div style={{ borderTop: '1px solid var(--color-border-subtle)', margin: '0.875rem 0' }} />
}

function NodeLink({
  nodeId, label, color, allNodes, onSelect,
}: {
  nodeId: string; label?: string; color?: string
  allNodes: GraphNode[]; onSelect: (id: string) => void
}) {
  const target = allNodes.find((n) => n.id === nodeId)
  const displayLabel = label ?? target?.label ?? nodeId
  const displayColor = color ?? NODE_GROUP_COLORS[(target?.group as OntologyNodeGroup) ?? 'Event']
  return (
    <button
      onClick={() => onSelect(nodeId)}
      style={{
        display: 'inline-flex', alignItems: 'center', gap: '0.25rem',
        background: 'none', border: 'none', padding: '0.125rem 0',
        color: displayColor, cursor: 'pointer', fontSize: '0.8125rem',
        textAlign: 'left', transition: 'opacity 120ms',
      }}
      onMouseEnter={(e) => { (e.currentTarget as HTMLButtonElement).style.opacity = '0.75' }}
      onMouseLeave={(e) => { (e.currentTarget as HTMLButtonElement).style.opacity = '1' }}
    >
      <span style={{
        width: '6px', height: '6px', borderRadius: '50%',
        background: displayColor, flexShrink: 0,
      }} />
      {displayLabel}
    </button>
  )
}

// ── Sentiment chip ────────────────────────────────────────────────────────────

const SENTIMENT_COLORS: Record<string, string> = {
  positive: '#3fb950', negative: '#f85149', neutral: '#8b949e',
  mixed: '#d29922', ambivalent: '#c084fc',
}

function SentimentChip({ value }: { value: string | null }) {
  if (!value) return null
  const c = SENTIMENT_COLORS[value] ?? '#8b949e'
  return (
    <span style={{
      display: 'inline-block', padding: '0.15rem 0.45rem',
      borderRadius: '9999px', fontSize: '0.6875rem',
      background: c + '22', color: c, border: `1px solid ${c}44`,
    }}>
      {value}
    </span>
  )
}

// ── Phase badge ───────────────────────────────────────────────────────────────

const PHASE_COLORS: Record<string, string> = {
  exposition: '#60a5fa', rising_action: '#f97316', climax: '#ef4444',
  falling_action: '#a78bfa', resolution: '#34d399',
}

function PhaseBadge({ value }: { value: string | null }) {
  if (!value) return null
  const c = PHASE_COLORS[value] ?? '#8b949e'
  const label = value.replace(/_/g, ' ')
  return (
    <span style={{
      display: 'inline-block', padding: '0.15rem 0.45rem',
      borderRadius: '0.25rem', fontSize: '0.6875rem',
      background: c + '22', color: c, border: `1px solid ${c}44`,
    }}>
      {label}
    </span>
  )
}

// ── Character detail ──────────────────────────────────────────────────────────

function CharacterDetail({
  node, allNodes, onSelect,
}: {
  node: GraphNode
  allNodes: GraphNode[]
  onSelect: (id: string) => void
}) {
  const aliases     = propArray(node, 'aliases')
  const description = prop(node, 'description')
  const gender      = prop(node, 'gender')
  const socialClass = prop(node, 'social_class')
  const eventIds    = propArray(node, 'participates_in_events')
  const relIds      = propArray(node, 'is_participant_in_relationships')

  // Sort events by story_time_order
  const sortedEvents = useMemo(() => {
    return eventIds
      .map((id) => allNodes.find((n) => n.id === id))
      .filter(Boolean)
      .sort((a, b) => {
        const at = Number((a as GraphNode).properties?.story_time_order ?? 0)
        const bt = Number((b as GraphNode).properties?.story_time_order ?? 0)
        return at - bt
      }) as GraphNode[]
  }, [eventIds, allNodes])

  return (
    <>
      {/* Meta row */}
      <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', marginBottom: '0.25rem' }}>
        {gender && (
          <span style={{ fontSize: '0.75rem', color: 'var(--color-text-secondary)' }}>
            {gender}
          </span>
        )}
        {socialClass && (
          <span style={{ fontSize: '0.75rem', color: 'var(--color-text-secondary)' }}>
            · {socialClass}
          </span>
        )}
      </div>

      {aliases.length > 0 && (
        <>
          <SectionHead>Also known as</SectionHead>
          <div style={{ color: 'var(--color-text-secondary)', fontSize: '0.8125rem', marginBottom: '0.25rem' }}>
            {aliases.join(', ')}
          </div>
        </>
      )}

      {description && (
        <>
          <Divider />
          <div style={{
            fontFamily: 'var(--font-serif)',
            fontSize: '0.9rem', color: 'var(--color-text-secondary)',
            lineHeight: 1.7, fontStyle: 'italic',
          }}>
            {description}
          </div>
        </>
      )}

      {/* Events list */}
      {sortedEvents.length > 0 && (
        <>
          <Divider />
          <SectionHead>Events ({sortedEvents.length})</SectionHead>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.25rem' }}>
            {sortedEvents.map((ev) => {
              const ch = prop(ev, 'chapter')
              const phase = prop(ev, 'narrative_phase')
              return (
                <div
                  key={ev.id}
                  style={{ display: 'flex', alignItems: 'flex-start', gap: '0.5rem' }}
                >
                  {ch && (
                    <span style={{
                      fontSize: '0.625rem', color: 'var(--color-text-muted)',
                      minWidth: '2.5rem', paddingTop: '0.15rem', flexShrink: 0,
                    }}>
                      Ch. {ch}
                    </span>
                  )}
                  <div style={{ flex: 1 }}>
                    <NodeLink
                      nodeId={ev.id}
                      label={ev.label}
                      allNodes={allNodes}
                      onSelect={onSelect}
                    />
                    {phase && (
                      <div style={{ marginTop: '0.1rem' }}>
                        <PhaseBadge value={phase} />
                      </div>
                    )}
                  </div>
                </div>
              )
            })}
          </div>
        </>
      )}

      {/* Relationships list */}
      {relIds.length > 0 && (
        <>
          <Divider />
          <SectionHead>Relationships ({relIds.length})</SectionHead>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.3rem' }}>
            {relIds.map((relId) => {
              const relNode = allNodes.find((n) => n.id === relId)
              if (!relNode) return null
              const participants  = propArray(relNode, 'participants')
              const otherId       = participants.find((p) => p !== node.id) ?? participants[0]
              const phaseLabel    = prop(relNode, 'phase_label')
              const sentiment     = prop(relNode, 'sentiment')
              return (
                <div
                  key={relId}
                  style={{
                    padding: '0.375rem 0.5rem',
                    border: '1px solid var(--color-border-subtle)',
                    borderRadius: '0.375rem',
                    background: 'var(--color-bg-elevated)',
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.375rem', flexWrap: 'wrap' }}>
                    <span style={{ fontSize: '0.6875rem', color: 'var(--color-text-muted)' }}>
                      {relNode.type.replace(/([A-Z])/g, ' $1').trim()}
                    </span>
                    {sentiment && <SentimentChip value={sentiment} />}
                  </div>
                  {otherId && (
                    <div style={{ marginTop: '0.25rem' }}>
                      <NodeLink nodeId={otherId} allNodes={allNodes} onSelect={onSelect} />
                    </div>
                  )}
                  {phaseLabel && (
                    <div style={{ fontSize: '0.6875rem', color: 'var(--color-text-muted)', marginTop: '0.2rem' }}>
                      {phaseLabel}
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        </>
      )}
    </>
  )
}

// ── Event detail ──────────────────────────────────────────────────────────────

function EventDetail({
  node, allNodes, onSelect,
}: {
  node: GraphNode
  allNodes: GraphNode[]
  onSelect: (id: string) => void
}) {
  const description   = prop(node, 'description')
  const excerptText   = prop(node, 'excerpt_text')
  const chapter       = prop(node, 'chapter')
  const narrativePhase= prop(node, 'narrative_phase')
  const sentiment     = prop(node, 'sentiment')
  const importance    = prop<number>(node, 'importance_score')
  const storyTime     = prop<number>(node, 'story_time_order')
  const locationId    = prop(node, 'location')
  const initiatorId   = prop(node, 'initiator')
  const participantIds= propArray(node, 'participants')
  const causesIds     = propArray(node, 'causes')
  const causedByIds   = propArray(node, 'caused_by')
  const themeIds      = propArray(node, 'embodies_themes')

  return (
    <>
      {/* Meta row */}
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.375rem', marginBottom: '0.5rem' }}>
        {chapter    && <span style={{ fontSize: '0.75rem', color: 'var(--color-text-secondary)' }}>Ch. {chapter}</span>}
        {storyTime  != null && <span style={{ fontSize: '0.75rem', color: 'var(--color-text-muted)' }}>· t={storyTime}</span>}
        {narrativePhase && <PhaseBadge value={narrativePhase} />}
        {sentiment  && <SentimentChip value={sentiment} />}
        {importance != null && (
          <span style={{
            fontSize: '0.6875rem', padding: '0.15rem 0.45rem',
            borderRadius: '9999px', background: 'var(--color-bg-overlay)',
            color: 'var(--color-text-secondary)',
          }}>
            imp. {(importance * 10).toFixed(1)}
          </span>
        )}
      </div>

      {description && (
        <p style={{
          margin: 0, fontSize: '0.8125rem',
          color: 'var(--color-text-secondary)', lineHeight: 1.6,
        }}>
          {description}
        </p>
      )}

      {/* Excerpt quote */}
      {excerptText && (
        <>
          <Divider />
          <blockquote className="novel-excerpt">
            &#8220;{excerptText}&#8221;
          </blockquote>
        </>
      )}

      {/* Participants */}
      {participantIds.length > 0 && (
        <>
          <Divider />
          <SectionHead>
            Participants{initiatorId ? ' (initiator marked ★)' : ''}
          </SectionHead>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.2rem' }}>
            {participantIds.map((pid) => (
              <div key={pid} style={{ display: 'flex', alignItems: 'center', gap: '0.375rem' }}>
                <NodeLink nodeId={pid} allNodes={allNodes} onSelect={onSelect} />
                {pid === initiatorId && (
                  <span style={{ fontSize: '0.625rem', color: 'var(--color-warning)' }}>★</span>
                )}
              </div>
            ))}
          </div>
        </>
      )}

      {/* Location */}
      {locationId && (
        <>
          <Divider />
          <SectionHead>Location</SectionHead>
          <NodeLink nodeId={locationId} allNodes={allNodes} onSelect={onSelect} />
        </>
      )}

      {/* Causal links */}
      {(causesIds.length > 0 || causedByIds.length > 0) && (
        <>
          <Divider />
          {causedByIds.length > 0 && (
            <>
              <SectionHead>Caused by</SectionHead>
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.2rem', marginBottom: '0.5rem' }}>
                {causedByIds.map((id) => (
                  <NodeLink key={id} nodeId={id} allNodes={allNodes} onSelect={onSelect} />
                ))}
              </div>
            </>
          )}
          {causesIds.length > 0 && (
            <>
              <SectionHead>Causes</SectionHead>
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.2rem' }}>
                {causesIds.map((id) => (
                  <NodeLink key={id} nodeId={id} allNodes={allNodes} onSelect={onSelect} />
                ))}
              </div>
            </>
          )}
        </>
      )}

      {/* Themes */}
      {themeIds.length > 0 && (
        <>
          <Divider />
          <SectionHead>Themes</SectionHead>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.3rem' }}>
            {themeIds.map((tid) => {
              const tn = allNodes.find((n) => n.id === tid)
              return (
                <button
                  key={tid}
                  onClick={() => onSelect(tid)}
                  style={{
                    padding: '0.175rem 0.45rem',
                    border: '1px solid #c084fc55',
                    borderRadius: '9999px',
                    background: '#c084fc15',
                    color: '#c084fc',
                    fontSize: '0.6875rem', cursor: 'pointer',
                  }}
                >
                  {tn?.label ?? tid}
                </button>
              )
            })}
          </div>
        </>
      )}
    </>
  )
}

// ── Relationship detail ───────────────────────────────────────────────────────

function buildPhaseChain(nodeId: string, allNodes: GraphNode[]): GraphNode[] {
  const chain: GraphNode[] = []
  const visited = new Set<string>()
  let cur: GraphNode | undefined = allNodes.find((n) => n.id === nodeId)
  while (cur && !visited.has(cur.id)) {
    visited.add(cur.id)
    chain.unshift(cur)
    const prevId = prop(cur, 'evolves_from')
    cur = prevId ? allNodes.find((n) => n.id === prevId) : undefined
  }
  return chain
}

function RelationshipDetail({
  node, allNodes, onSelect,
}: {
  node: GraphNode
  allNodes: GraphNode[]
  onSelect: (id: string) => void
}) {
  const participants  = propArray(node, 'participants')
  const description   = prop(node, 'description')
  const sentiment     = prop(node, 'sentiment')
  const intensity     = prop<number>(node, 'intensity')

  // Build the phase chain (oldest → current)
  const phaseChain = useMemo(
    () => buildPhaseChain(node.id, allNodes),
    [node.id, allNodes],
  )

  return (
    <>
      {/* Participants */}
      {participants.length >= 2 && (
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.5rem', flexWrap: 'wrap' }}>
          <NodeLink nodeId={participants[0]} allNodes={allNodes} onSelect={onSelect} />
          <span style={{ color: 'var(--color-text-muted)', fontSize: '0.75rem' }}>↔</span>
          <NodeLink nodeId={participants[1]} allNodes={allNodes} onSelect={onSelect} />
        </div>
      )}

      {/* Current state */}
      <div style={{ display: 'flex', gap: '0.375rem', flexWrap: 'wrap', marginBottom: '0.5rem' }}>
        {sentiment  && <SentimentChip value={sentiment} />}
        {intensity != null && (
          <span style={{
            fontSize: '0.6875rem', padding: '0.15rem 0.45rem',
            borderRadius: '9999px', background: 'var(--color-bg-overlay)',
            color: 'var(--color-text-secondary)',
          }}>
            intensity {Math.round(intensity * 100)}%
          </span>
        )}
      </div>

      {description && (
        <p style={{
          margin: 0, fontSize: '0.8125rem',
          color: 'var(--color-text-secondary)', lineHeight: 1.6,
        }}>
          {description}
        </p>
      )}

      {/* Phase history */}
      {phaseChain.length > 1 && (
        <>
          <Divider />
          <SectionHead>Phase history ({phaseChain.length} phases)</SectionHead>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0' }}>
            {phaseChain.map((phase, i) => {
              const phaseLabel = prop(phase, 'phase_label')
              const phaseSentiment = prop(phase, 'sentiment')
              const phaseSTO   = prop<number>(phase, 'story_time_order')
              const isCurrent  = i === phaseChain.length - 1
              return (
                <div key={phase.id} style={{ display: 'flex', gap: '0.625rem', alignItems: 'flex-start' }}>
                  {/* Timeline stem */}
                  <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', flexShrink: 0 }}>
                    <div style={{
                      width: '10px', height: '10px', borderRadius: '50%', flexShrink: 0,
                      background: isCurrent ? 'var(--color-accent)' : 'var(--color-border)',
                      border: isCurrent ? '2px solid var(--color-accent-hover)' : '2px solid var(--color-border)',
                      marginTop: i === 0 ? '0.375rem' : 0,
                    }} />
                    {!isCurrent && (
                      <div style={{
                        width: '1px', flex: 1, minHeight: '1.5rem',
                        background: 'var(--color-border)',
                      }} />
                    )}
                  </div>
                  {/* Content */}
                  <div style={{ flex: 1, paddingTop: i === 0 ? '0.2rem' : 0, paddingBottom: '0.625rem' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.375rem', flexWrap: 'wrap' }}>
                      {phaseLabel ? (
                        <span style={{
                          fontSize: '0.75rem', fontWeight: isCurrent ? 600 : 400,
                          color: isCurrent ? 'var(--color-text-primary)' : 'var(--color-text-secondary)',
                        }}>
                          {phaseLabel}
                        </span>
                      ) : (
                        <span style={{ fontSize: '0.75rem', color: 'var(--color-text-muted)' }}>
                          Phase {i + 1}
                        </span>
                      )}
                      {phaseSentiment && <SentimentChip value={phaseSentiment} />}
                    </div>
                    {phaseSTO != null && (
                      <div style={{ fontSize: '0.6875rem', color: 'var(--color-text-muted)', marginTop: '0.1rem' }}>
                        t = {phaseSTO}
                      </div>
                    )}
                  </div>
                </div>
              )
            })}
          </div>
        </>
      )}
    </>
  )
}

// ── Generic fallback ──────────────────────────────────────────────────────────

function GenericDetail({ node }: { node: GraphNode }) {
  const description = prop(node, 'description')
  const keys = Object.keys(node.properties ?? {}).filter(
    (k) => !['description', 'aliases', 'canonical_name'].includes(k),
  )
  return (
    <>
      {description && (
        <p style={{
          margin: '0 0 0.875rem',
          fontSize: '0.8125rem', color: 'var(--color-text-secondary)', lineHeight: 1.6,
        }}>
          {description}
        </p>
      )}
      {keys.length > 0 && (
        <>
          <SectionHead>Properties</SectionHead>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.75rem' }}>
            <tbody>
              {keys.map((k) => {
                const v = node.properties![k]
                const display = Array.isArray(v) ? (v as unknown[]).join(', ') : String(v)
                if (!display || display === 'null') return null
                return (
                  <tr key={k}>
                    <td style={{
                      padding: '0.25rem 0.5rem 0.25rem 0',
                      color: 'var(--color-text-muted)', verticalAlign: 'top',
                      whiteSpace: 'nowrap', paddingRight: '0.75rem',
                    }}>
                      {k.replace(/_/g, ' ')}
                    </td>
                    <td style={{ padding: '0.25rem 0', color: 'var(--color-text-secondary)', wordBreak: 'break-word' }}>
                      {display}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </>
      )}
    </>
  )
}

// ── Main export ───────────────────────────────────────────────────────────────

export default function NodeDetail() {
  const selectedNodeId     = useGraphStore((s) => s.selectedNodeId)
  const graphData          = useGraphStore((s) => s.graphData)
  const selectNode         = useGraphStore((s) => s.selectNode)
  const setDetailPanelOpen = useGraphStore((s) => s.setDetailPanelOpen)

  const allNodes = graphData?.nodes ?? []
  const node     = selectedNodeId ? allNodes.find((n) => n.id === selectedNodeId) : null

  if (!node) return null

  const groupColor = NODE_GROUP_COLORS[node.group as OntologyNodeGroup] ?? '#8b949e'
  const typeLabel  = node.type.replace(/([A-Z])/g, ' $1').trim()

  return (
    <div style={{ padding: '1rem', fontSize: '0.8125rem', color: 'var(--color-text-primary)' }}>

      {/* ── Header ────────────────────────────────────────────────────────── */}
      <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: '0.5rem', marginBottom: '0.5rem' }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <h2 style={{
            margin: '0 0 0.375rem',
            fontSize: '1rem', fontWeight: 600,
            color: 'var(--color-text-primary)',
            lineHeight: 1.3,
            overflow: 'hidden', textOverflow: 'ellipsis',
          }}>
            {node.label}
          </h2>
          <TypeBadge label={typeLabel} color={groupColor} />
        </div>

        {/* Close button */}
        <button
          onClick={() => {
            selectNode(null)
            setDetailPanelOpen(false)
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
            ;(e.currentTarget as HTMLButtonElement).style.borderColor = 'var(--color-text-muted)'
          }}
          onMouseLeave={(e) => {
            ;(e.currentTarget as HTMLButtonElement).style.color = 'var(--color-text-muted)'
            ;(e.currentTarget as HTMLButtonElement).style.borderColor = 'var(--color-border)'
          }}
        >
          ×
        </button>
      </div>

      {/* ── Group-specific content ─────────────────────────────────────────── */}
      {node.group === 'Character' && (
        <CharacterDetail node={node} allNodes={allNodes} onSelect={selectNode} />
      )}
      {node.group === 'Event' && (
        <EventDetail node={node} allNodes={allNodes} onSelect={selectNode} />
      )}
      {node.group === 'Relationship' && (
        <RelationshipDetail node={node} allNodes={allNodes} onSelect={selectNode} />
      )}
      {!['Character', 'Event', 'Relationship'].includes(node.group) && (
        <GenericDetail node={node} />
      )}
    </div>
  )
}
