/**
 * FilterPanel
 *
 * Left sidebar for the graph view. Contains:
 *   - Entity search (SearchBar — selects + focuses node in graph)
 *   - Node group toggles (Character / Event / Location / PhysicalObject /
 *                         AbstractConcept / Relationship)
 *   - Edge type toggles (key relationship types)
 *   - Chapter range dual-handle slider
 *   - Importance threshold slider
 *   - Theme tag multi-select chips
 *   - Visible stats + clear-filters button
 *
 * Stores: graphStore (filters, filteredNodes/Edges, graphData, all setters)
 */

import { useMemo }       from 'react'
import { useGraphStore } from '@/stores'
import SearchBar         from './SearchBar'
import type { OntologyNodeGroup, ObjectPropertyName } from '@/types/enums'
import { NODE_GROUP_COLORS, OBJECT_PROPERTY_LABELS }  from '@/types/enums'

// ── Node groups ───────────────────────────────────────────────────────────────

const NODE_GROUPS: { id: OntologyNodeGroup; label: string }[] = [
  { id: 'Character',       label: 'Characters'   },
  { id: 'Event',           label: 'Events'        },
  { id: 'Location',        label: 'Locations'     },
  { id: 'PhysicalObject',  label: 'Objects'       },
  { id: 'AbstractConcept', label: 'Concepts'      },
  { id: 'Relationship',    label: 'Relationships' },
]

// ── Edge types shown in the filter panel ─────────────────────────────────────

const EDGE_TYPES: { id: ObjectPropertyName; color: string }[] = [
  { id: 'participatesIn',      color: '#6e7681' },
  { id: 'hasEventParticipant', color: '#6e7681' },
  { id: 'causes',              color: '#f97316' },
  { id: 'precedes',            color: '#8b949e' },
  { id: 'follows',             color: '#8b949e' },
  { id: 'occursAt',            color: '#4ade80' },
  { id: 'evolvesFrom',         color: '#818cf8' },
  { id: 'embodies',            color: '#c084fc' },
]

// ── Dual-range slider ─────────────────────────────────────────────────────────

function DualRangeSlider({
  min, max, low, high, onChange,
}: {
  min: number; max: number; low: number; high: number
  onChange: (low: number, high: number) => void
}) {
  if (min >= max) return null
  const span    = max - min
  const pctLow  = ((low  - min) / span) * 100
  const pctHigh = ((high - min) / span) * 100
  return (
    <div style={{ position: 'relative', height: '24px' }}>
      {/* Track background */}
      <div style={{
        position: 'absolute', top: '50%', left: 0, right: 0,
        height: '3px', transform: 'translateY(-50%)',
        background: 'var(--color-bg-overlay)', borderRadius: '2px',
      }} />
      {/* Active fill */}
      <div style={{
        position: 'absolute', top: '50%',
        left: `${pctLow}%`, right: `${100 - pctHigh}%`,
        height: '3px', transform: 'translateY(-50%)',
        background: 'var(--color-accent)', borderRadius: '2px',
      }} />
      {/* Low range input */}
      <input
        type="range" min={min} max={max} value={low}
        onChange={(e) => onChange(Math.min(+e.target.value, high - 1), high)}
        style={{
          position: 'absolute', width: '100%', height: '100%',
          opacity: 0, cursor: 'pointer', margin: 0, padding: 0,
          zIndex: low > max - 2 ? 5 : 3,
        }}
      />
      {/* High range input */}
      <input
        type="range" min={min} max={max} value={high}
        onChange={(e) => onChange(low, Math.max(+e.target.value, low + 1))}
        style={{
          position: 'absolute', width: '100%', height: '100%',
          opacity: 0, cursor: 'pointer', margin: 0, padding: 0, zIndex: 4,
        }}
      />
      {/* Visual thumb — low */}
      <div style={{
        position: 'absolute', left: `${pctLow}%`, top: '50%',
        transform: 'translate(-50%, -50%)',
        width: '12px', height: '12px', borderRadius: '50%',
        background: 'var(--color-accent)', border: '2px solid var(--color-bg-surface)',
        pointerEvents: 'none',
      }} />
      {/* Visual thumb — high */}
      <div style={{
        position: 'absolute', left: `${pctHigh}%`, top: '50%',
        transform: 'translate(-50%, -50%)',
        width: '12px', height: '12px', borderRadius: '50%',
        background: 'var(--color-accent)', border: '2px solid var(--color-bg-surface)',
        pointerEvents: 'none',
      }} />
    </div>
  )
}

// ── Section wrapper ───────────────────────────────────────────────────────────

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div style={{ paddingBottom: '0.875rem', borderBottom: '1px solid var(--color-border-subtle)' }}>
      <div style={{
        fontSize: '0.625rem', fontWeight: 600, letterSpacing: '0.09em',
        color: 'var(--color-text-muted)', textTransform: 'uppercase',
        marginBottom: '0.5rem',
      }}>
        {title}
      </div>
      {children}
    </div>
  )
}

// ── Toggle pill ───────────────────────────────────────────────────────────────

function TogglePill({
  active, color, label, onClick,
}: {
  active: boolean; color: string; label: string; onClick: () => void
}) {
  return (
    <button
      onClick={onClick}
      style={{
        display: 'inline-flex', alignItems: 'center', gap: '0.3rem',
        padding: '0.2rem 0.5rem',
        border: `1px solid ${active ? color + '70' : 'var(--color-border)'}`,
        borderRadius: '9999px',
        background: active ? color + '22' : 'transparent',
        color: active ? color : 'var(--color-text-muted)',
        fontSize: '0.71875rem', cursor: 'pointer',
        transition: 'background 120ms, color 120ms, border-color 120ms',
      }}
    >
      <span style={{
        width: '6px', height: '6px', borderRadius: '50%', flexShrink: 0,
        background: active ? color : 'var(--color-text-muted)',
        transition: 'background 120ms',
      }} />
      {label}
    </button>
  )
}

// ── Main component ────────────────────────────────────────────────────────────

export default function FilterPanel() {
  const graphData             = useGraphStore((s) => s.graphData)
  const filters               = useGraphStore((s) => s.filters)
  const filteredNodes         = useGraphStore((s) => s.filteredNodes)
  const filteredEdges         = useGraphStore((s) => s.filteredEdges)
  const toggleNodeGroup       = useGraphStore((s) => s.toggleNodeGroup)
  const toggleEdgeType        = useGraphStore((s) => s.toggleEdgeType)
  const setEdgeTypeFilter     = useGraphStore((s) => s.setEdgeTypeFilter)
  const setChapterRange       = useGraphStore((s) => s.setChapterRange)
  const setImportanceThreshold= useGraphStore((s) => s.setImportanceThreshold)
  const setThemeTags          = useGraphStore((s) => s.setThemeTags)
  const clearFilters          = useGraphStore((s) => s.clearFilters)
  const selectNode            = useGraphStore((s) => s.selectNode)

  // Chapter range derived from event nodes
  const { minCh, maxCh } = useMemo(() => {
    if (!graphData) return { minCh: 1, maxCh: 1 }
    let lo = Infinity, hi = -Infinity
    for (const n of graphData.nodes) {
      if (n.group !== 'Event') continue
      const ch = Number(n.properties?.chapter)
      if (!Number.isFinite(ch)) continue
      if (ch < lo) lo = ch
      if (ch > hi) hi = ch
    }
    return { minCh: lo === Infinity ? 1 : lo, maxCh: hi === -Infinity ? 1 : hi }
  }, [graphData])

  // Theme/concept nodes for the chip multi-select
  const themeNodes = useMemo(
    () => graphData?.nodes.filter((n) => n.group === 'AbstractConcept') ?? [],
    [graphData],
  )

  const chLow  = filters.chapterRange?.[0] ?? minCh
  const chHigh = filters.chapterRange?.[1] ?? maxCh

  const isFiltered =
    filters.nodeGroups.size < 6     ||
    filters.edgeTypes.size > 0      ||
    filters.chapterRange !== null   ||
    filters.importanceThreshold > 0 ||
    filters.themeTags.length > 0

  return (
    <div style={{
      padding: '0.875rem 0.75rem',
      display: 'flex', flexDirection: 'column', gap: '0.875rem',
      fontSize: '0.8125rem', color: 'var(--color-text-primary)',
    }}>

      {/* ── Search ──────────────────────────────────────────────────────────── */}
      <Section title="Find entity">
        <SearchBar
          nodes={graphData?.nodes ?? []}
          onSelect={(id) => selectNode(id)}
        />
      </Section>

      {/* ── Node groups ─────────────────────────────────────────────────────── */}
      <Section title="Node types">
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.375rem' }}>
          {NODE_GROUPS.map(({ id, label }) => (
            <TogglePill
              key={id}
              active={filters.nodeGroups.has(id)}
              color={NODE_GROUP_COLORS[id]}
              label={label}
              onClick={() => toggleNodeGroup(id)}
            />
          ))}
        </div>
      </Section>

      {/* ── Edge types ──────────────────────────────────────────────────────── */}
      <Section title="Relationships">
        <button
          onClick={() => setEdgeTypeFilter(new Set())}
          style={{
            display: 'inline-block', marginBottom: '0.375rem',
            fontSize: '0.6875rem', padding: '0.15rem 0.45rem',
            border: `1px solid ${filters.edgeTypes.size === 0 ? 'var(--color-accent)' : 'var(--color-border)'}`,
            borderRadius: '0.25rem',
            background: filters.edgeTypes.size === 0 ? 'var(--color-accent-muted)' : 'transparent',
            color: filters.edgeTypes.size === 0 ? 'var(--color-accent)' : 'var(--color-text-muted)',
            cursor: 'pointer', transition: 'all 120ms',
          }}
        >
          All types
        </button>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.3rem' }}>
          {EDGE_TYPES.map(({ id, color }) => (
            <TogglePill
              key={id}
              active={filters.edgeTypes.has(id)}
              color={color}
              label={OBJECT_PROPERTY_LABELS[id] ?? id}
              onClick={() => toggleEdgeType(id)}
            />
          ))}
        </div>
      </Section>

      {/* ── Chapter range ───────────────────────────────────────────────────── */}
      {maxCh > minCh && (
        <Section title="Chapter range">
          <div style={{
            display: 'flex', justifyContent: 'space-between', marginBottom: '0.375rem',
            color: 'var(--color-text-secondary)', fontSize: '0.75rem',
          }}>
            <span>Ch. {chLow}</span>
            <span>Ch. {chHigh}</span>
          </div>
          <DualRangeSlider
            min={minCh} max={maxCh} low={chLow} high={chHigh}
            onChange={(lo, hi) => {
              setChapterRange(lo === minCh && hi === maxCh ? null : [lo, hi])
            }}
          />
          {filters.chapterRange && (
            <button
              onClick={() => setChapterRange(null)}
              style={{
                marginTop: '0.375rem', fontSize: '0.6875rem',
                color: 'var(--color-text-muted)', background: 'none',
                border: 'none', cursor: 'pointer', padding: 0,
              }}
            >
              Reset range
            </button>
          )}
        </Section>
      )}

      {/* ── Importance threshold ────────────────────────────────────────────── */}
      <Section title="Min. importance">
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.625rem' }}>
          <input
            type="range" min={0} max={1} step={0.05}
            value={filters.importanceThreshold}
            onChange={(e) => setImportanceThreshold(+e.target.value)}
            style={{ flex: 1, accentColor: 'var(--color-accent)', cursor: 'pointer' }}
          />
          <span style={{
            fontSize: '0.75rem', color: 'var(--color-text-secondary)',
            minWidth: '2rem', textAlign: 'right',
          }}>
            {filters.importanceThreshold > 0
              ? (filters.importanceThreshold * 10).toFixed(1)
              : 'off'}
          </span>
        </div>
        <div style={{ fontSize: '0.6875rem', color: 'var(--color-text-muted)', marginTop: '0.2rem' }}>
          Hides events below this score
        </div>
      </Section>

      {/* ── Theme tags ──────────────────────────────────────────────────────── */}
      {themeNodes.length > 0 && (
        <Section title="Themes">
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.3rem' }}>
            {themeNodes.map((n) => {
              const active = filters.themeTags.includes(n.id)
              return (
                <button
                  key={n.id}
                  onClick={() =>
                    setThemeTags(
                      active
                        ? filters.themeTags.filter((t) => t !== n.id)
                        : [...filters.themeTags, n.id],
                    )
                  }
                  style={{
                    padding: '0.175rem 0.45rem',
                    border: `1px solid ${active ? '#c084fc70' : 'var(--color-border)'}`,
                    borderRadius: '9999px',
                    background: active ? '#c084fc22' : 'transparent',
                    color: active ? '#c084fc' : 'var(--color-text-muted)',
                    fontSize: '0.6875rem', cursor: 'pointer', transition: 'all 120ms',
                  }}
                >
                  {n.label}
                </button>
              )
            })}
          </div>
        </Section>
      )}

      {/* ── Stats + clear ───────────────────────────────────────────────────── */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
        <span style={{ fontSize: '0.6875rem', color: 'var(--color-text-muted)', lineHeight: 1.4 }}>
          {filteredNodes.length} nodes · {filteredEdges.length} edges
          {graphData && (
            <span style={{ opacity: 0.55 }}>
              {' '}/ {graphData.nodes.length} · {graphData.edges.length}
            </span>
          )}
        </span>
        {isFiltered && (
          <button
            onClick={clearFilters}
            style={{
              fontSize: '0.6875rem', padding: '0.2rem 0.5rem',
              border: '1px solid var(--color-border)', borderRadius: '0.25rem',
              background: 'transparent', color: 'var(--color-text-secondary)',
              cursor: 'pointer', transition: 'color 120ms, border-color 120ms',
              flexShrink: 0,
            }}
          >
            Clear all
          </button>
        )}
      </div>

      {/* ── Empty-filter guidance ────────────────────────────────────────────── */}
      {filteredNodes.length === 0 && isFiltered && (
        <div style={{
          padding: '0.875rem 0.75rem',
          background: 'rgba(200,146,42,0.06)',
          border: '1px solid rgba(200,146,42,0.15)',
          borderRadius: '6px',
        }}>
          <p style={{
            margin: '0 0 0.5rem',
            fontSize: '0.75rem',
            color: 'var(--color-accent)',
            fontWeight: 600,
          }}>
            No nodes match these filters
          </p>
          <p style={{
            margin: '0 0 0.625rem',
            fontSize: '0.6875rem',
            color: 'var(--color-text-muted)',
            lineHeight: 1.6,
          }}>
            {filters.chapterRange !== null && (
              <>Try widening the chapter range. </>
            )}
            {filters.importanceThreshold > 0 && (
              <>Lowering the importance threshold will reveal more nodes. </>
            )}
            {filters.nodeGroups.size < 6 && (
              <>Re-enable some node types to see their connections. </>
            )}
          </p>
          <button
            onClick={clearFilters}
            style={{
              fontSize: '0.6875rem', padding: '0.25rem 0.625rem',
              border: '1px solid rgba(200,146,42,0.3)',
              borderRadius: '4px',
              background: 'transparent',
              color: 'var(--color-accent)',
              cursor: 'pointer',
            }}
          >
            Reset all filters
          </button>
        </div>
      )}
    </div>
  )
}
