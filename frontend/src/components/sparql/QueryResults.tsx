/**
 * QueryResults
 *
 * Renders the result of the last SPARQL query execution.
 *
 * Tabs: [Table] [Raw JSON]
 *   Table — dynamic columns from result.columns, rows from result.rows.
 *           URI cells are clickable: if the URI maps to a graph entity it
 *           navigates to the graph view with that node selected.
 *           A "Visualize Results" button appears when the result has an
 *           SPO-like shape (exactly 3 columns), rendering a mini force-
 *           directed graph of the query result.
 *   Raw JSON — pretty-printed JSON of the full result object.
 *
 * Row count + column count badge in the header.
 * Error banner when sparqlStore.error is set (query failed before results).
 * Empty state when no query has been run yet.
 *
 * Stores: sparqlStore (result, isLoading, error, queryNovelId)
 */

import { useMemo, useState } from 'react'
import { useNavigate }                     from 'react-router-dom'
import { forceSimulation, forceLink, forceManyBody, forceCenter, forceCollide }
  from 'd3-force'
import { useSparqlStore, useGraphStore }  from '@/stores'

// ── Types ─────────────────────────────────────────────────────────────────────

type Row = Record<string, string | null>

// ── URI helpers ───────────────────────────────────────────────────────────────

/** Return true if the string looks like an absolute URI. */
function isUri(val: string | null): val is string {
  return typeof val === 'string' && (val.startsWith('http://') || val.startsWith('https://'))
}

/**
 * Given a URI, try to extract a graph node id from it.
 * e.g. http://narrative-ontology.org/narr#SomeEntity → "narr:SomeEntity"
 * Falls back to the last path / fragment segment.
 */
function localPart(uri: string): string {
  const hashIdx  = uri.lastIndexOf('#')
  const slashIdx = uri.lastIndexOf('/')
  const sep = Math.max(hashIdx, slashIdx)
  return sep >= 0 ? uri.slice(sep + 1) : uri
}

// ── SPO detection ─────────────────────────────────────────────────────────────

const SPO_NAMES = new Set(['s', 'p', 'o', 'subject', 'predicate', 'object'])

function detectSpo(columns: string[]): { subj: string; pred: string; obj: string } | null {
  if (columns.length !== 3) return null
  const [a, b, c] = columns
  // Accept any 3-column result; use column names to hint which is predicate
  const lc = columns.map((x) => x.toLowerCase())
  const predIdx = lc.findIndex((x) => x.includes('pred') || x === 'p')
  if (predIdx >= 0) {
    const others = [0, 1, 2].filter((i) => i !== predIdx)
    return { subj: columns[others[0]], pred: columns[predIdx], obj: columns[others[1]] }
  }
  // Fall back: columns are subject / predicate / object in order
  if (SPO_NAMES.has(a.toLowerCase()) || SPO_NAMES.has(b.toLowerCase())) {
    return { subj: a, pred: b, obj: c }
  }
  // Accept any 3-column result as potential SPO
  return { subj: a, pred: b, obj: c }
}

// ── Mini force-graph ──────────────────────────────────────────────────────────

interface MiniNode {
  id:    string
  label: string
  group: number   // 0 = subject, 1 = object
  x?:   number
  y?:   number
}

interface MiniLink {
  source: MiniNode | string
  target: MiniNode | string
  label:  string
}

function useMiniLayout(
  subj: string,
  pred: string,
  obj:  string,
  rows: Row[],
): { nodes: MiniNode[]; links: MiniLink[] } {
  return useMemo(() => {
    const nodeMap = new Map<string, MiniNode>()
    const addNode = (val: string | null, group: number) => {
      if (!val) return
      if (!nodeMap.has(val)) {
        nodeMap.set(val, { id: val, label: localPart(val), group })
      }
    }

    for (const row of rows) {
      addNode(row[subj], 0)
      addNode(row[obj],  1)
    }

    const nodes = [...nodeMap.values()]
    const rawLinks = rows
      .filter((r) => r[subj] && r[obj])
      .map((r) => ({
        source: r[subj]!,
        target: r[obj]!,
        label:  r[pred] ? localPart(r[pred]!) : '',
      }))

    // Deduplicate links with the same source + target
    const seen  = new Set<string>()
    const links = rawLinks.filter((l) => {
      const k = `${l.source}\0${l.target}`
      if (seen.has(k)) return false
      seen.add(k)
      return true
    })

    // Run d3-force synchronously
    const sim = forceSimulation<MiniNode>(nodes)
      .force('link',      forceLink<MiniNode, MiniLink>(links as MiniLink[])
        .id((d) => d.id).distance(90).strength(0.6))
      .force('charge',    forceManyBody().strength(-140))
      .force('center',    forceCenter(220, 160))
      .force('collision', forceCollide<MiniNode>(22))
      .stop()

    for (let i = 0; i < 300; i++) sim.tick()

    return { nodes, links: links as MiniLink[] }
  }, [subj, pred, obj, rows])
}

const MINI_W = 440
const MINI_H = 320

function MiniGraph({
  subj, pred, obj, rows,
}: {
  subj: string; pred: string; obj: string; rows: Row[]
}) {
  const { nodes, links } = useMiniLayout(subj, pred, obj, rows)

  return (
    <svg
      width={MINI_W}
      height={MINI_H}
      style={{
        display: 'block',
        background: 'var(--color-bg-elevated)',
        border: '1px solid var(--color-border)',
        borderRadius: '0.5rem',
        overflow: 'visible',
      }}
    >
      <defs>
        <marker
          id="mini-arrow"
          markerWidth="8" markerHeight="8"
          refX="6" refY="3"
          orient="auto"
        >
          <path d="M0,0 L0,6 L8,3 z" fill="var(--color-text-muted)" />
        </marker>
      </defs>

      {/* Edges */}
      {links.map((l, i) => {
        const s = l.source as MiniNode
        const t = l.target as MiniNode
        if (!s.x || !t.x) return null
        const mx = (s.x + t.x) / 2
        const my = (s.y! + t.y!) / 2
        return (
          <g key={i}>
            <line
              x1={s.x} y1={s.y} x2={t.x} y2={t.y}
              stroke="var(--color-border)"
              strokeWidth={1.5}
              markerEnd="url(#mini-arrow)"
            />
            {l.label && (
              <text
                x={mx} y={my - 4}
                textAnchor="middle"
                fontSize="9"
                fill="var(--color-text-muted)"
              >
                {l.label}
              </text>
            )}
          </g>
        )
      })}

      {/* Nodes */}
      {nodes.map((n) => {
        const x = n.x ?? MINI_W / 2
        const y = n.y ?? MINI_H / 2
        const color = n.group === 0 ? '#79c0ff' : '#c084fc'
        return (
          <g key={n.id} transform={`translate(${x},${y})`}>
            <circle r={14} fill={color + '30'} stroke={color} strokeWidth={1.5} />
            <text
              y={24}
              textAnchor="middle"
              fontSize="9"
              fill="var(--color-text-secondary)"
              style={{ maxWidth: '80px' }}
            >
              {n.label.length > 14 ? n.label.slice(0, 13) + '…' : n.label}
            </text>
          </g>
        )
      })}
    </svg>
  )
}

// ── Results table ─────────────────────────────────────────────────────────────

function UriCell({
  value,
  novelId,
  graphNodeIds,
}: {
  value: string | null
  novelId: string | null
  graphNodeIds: Set<string>
}) {
  const navigate   = useNavigate()
  const selectNode = useGraphStore((s) => s.selectNode)

  if (value === null) {
    return <span style={{ color: 'var(--color-text-muted)', fontStyle: 'italic' }}>—</span>
  }

  if (!isUri(value)) {
    return <span>{value}</span>
  }

  const local      = localPart(value)
  const isEntity   = graphNodeIds.has(value) || graphNodeIds.has(local)
  const nodeId     = graphNodeIds.has(value) ? value : local

  const handleClick = () => {
    if (isEntity && novelId) {
      selectNode(nodeId)
      navigate(`/explore/${novelId}/graph`)
    }
  }

  return (
    <span
      onClick={isEntity ? handleClick : undefined}
      title={value}
      style={{
        color: isEntity ? 'var(--color-accent)' : 'var(--color-text-secondary)',
        cursor: isEntity ? 'pointer' : 'default',
        textDecoration: isEntity ? 'underline' : 'none',
        fontSize: 'inherit',
        wordBreak: 'break-all',
      }}
    >
      {local}
    </span>
  )
}

// ── Main component ────────────────────────────────────────────────────────────

type Tab = 'table' | 'json'

export default function QueryResults() {
  const result    = useSparqlStore((s) => s.result)
  const isLoading = useSparqlStore((s) => s.isLoading)
  const error     = useSparqlStore((s) => s.error)
  const novelId   = useSparqlStore((s) => s.queryNovelId)
  const graphData = useGraphStore((s) => s.graphData)

  const [tab,         setTab]         = useState<Tab>('table')
  const [showMini,    setShowMini]    = useState(false)

  // Set of node IDs in the current graph for URI matching
  const graphNodeIds = useMemo<Set<string>>(
    () => new Set(graphData?.nodes.map((n) => n.id) ?? []),
    [graphData],
  )

  const spoShape = useMemo(
    () => result ? detectSpo(result.columns) : null,
    [result],
  )

  // Loading skeleton
  if (isLoading) {
    return (
      <div style={{
        display: 'flex', alignItems: 'center', justifyContent: 'center',
        padding: '3rem', color: 'var(--color-text-muted)', fontSize: '0.875rem',
      }}>
        <span style={{
          width: '16px', height: '16px', borderRadius: '50%', marginRight: '0.625rem',
          border: '2px solid var(--color-border)', borderTopColor: 'var(--color-accent)',
          display: 'inline-block', animation: 'sp-spin 0.6s linear infinite',
        }} />
        Running query…
      </div>
    )
  }

  // Error state
  if (error && !result) {
    return (
      <div style={{
        padding: '1rem',
        background: 'rgba(249,115,22,0.08)',
        borderTop: '1px solid rgba(249,115,22,0.3)',
        color: '#f97316', fontSize: '0.8125rem', fontFamily: 'monospace',
        whiteSpace: 'pre-wrap', wordBreak: 'break-word',
      }}>
        {error}
      </div>
    )
  }

  // Empty state
  if (!result) {
    return (
      <div style={{
        display: 'flex', alignItems: 'center', justifyContent: 'center',
        padding: '3rem', color: 'var(--color-text-muted)', fontSize: '0.875rem',
        flexDirection: 'column', gap: '0.5rem',
      }}>
        <span style={{ fontSize: '1.5rem', opacity: 0.3 }}>⬡</span>
        Run a query to see results
      </div>
    )
  }

  // Zero rows
  if (result.row_count === 0) {
    return (
      <div style={{
        padding: '2rem 1.5rem',
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        gap: '0.625rem',
        textAlign: 'center',
      }}>
        <span style={{ fontSize: '1.5rem', opacity: 0.25 }}>◇</span>
        <p style={{ margin: 0, color: 'var(--color-text-primary)', fontSize: '0.8125rem', fontWeight: 500 }}>
          Query returned no results
        </p>
        <p style={{
          margin: 0,
          color: 'var(--color-text-muted)',
          fontSize: '0.75rem',
          lineHeight: 1.6,
          maxWidth: '26rem',
        }}>
          This can happen when the entity names or IDs don't match what's in the graph.
          Try checking the SPARQL prefixes above, or use <code style={{ fontSize: '0.7rem' }}>FILTER(CONTAINS(...))</code> for partial name matching.
        </p>
      </div>
    )
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column' }}>

      {/* ── Header bar ────────────────────────────────────────────────────── */}
      <div style={{
        display: 'flex', alignItems: 'center', gap: '0.5rem',
        padding: '0.5rem 0.875rem',
        borderBottom: '1px solid var(--color-border)',
        background: 'var(--color-bg-surface)',
        flexShrink: 0,
      }}>
        {/* Tabs */}
        {(['table', 'json'] as Tab[]).map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            style={{
              padding: '0.2rem 0.6rem',
              border: `1px solid ${tab === t ? 'var(--color-accent)' : 'var(--color-border)'}`,
              borderRadius: '0.25rem',
              background: tab === t ? 'var(--color-accent-muted)' : 'transparent',
              color: tab === t ? 'var(--color-accent)' : 'var(--color-text-muted)',
              fontSize: '0.6875rem', fontWeight: tab === t ? 600 : 400, cursor: 'pointer',
              textTransform: 'capitalize',
            }}
          >
            {t === 'table' ? 'Table' : 'Raw JSON'}
          </button>
        ))}

        {/* Badges */}
        <span style={{
          marginLeft: '0.25rem',
          padding: '0.15rem 0.45rem',
          borderRadius: '9999px',
          background: 'var(--color-bg-overlay)',
          fontSize: '0.6875rem', color: 'var(--color-text-secondary)',
        }}>
          {result.row_count} row{result.row_count !== 1 ? 's' : ''}
        </span>
        <span style={{
          padding: '0.15rem 0.45rem',
          borderRadius: '9999px',
          background: 'var(--color-bg-overlay)',
          fontSize: '0.6875rem', color: 'var(--color-text-secondary)',
        }}>
          {result.columns.length} col{result.columns.length !== 1 ? 's' : ''}
        </span>

        <div style={{ flex: 1 }} />

        {/* Visualize button for SPO-shaped results */}
        {spoShape && (
          <button
            onClick={() => setShowMini((v) => !v)}
            style={{
              padding: '0.2rem 0.6rem',
              border: `1px solid ${showMini ? 'var(--color-accent)' : 'var(--color-border)'}`,
              borderRadius: '0.25rem',
              background: showMini ? 'var(--color-accent-muted)' : 'transparent',
              color: showMini ? 'var(--color-accent)' : 'var(--color-text-muted)',
              fontSize: '0.6875rem', cursor: 'pointer',
            }}
          >
            {showMini ? 'Hide Graph' : 'Visualize Results'}
          </button>
        )}
      </div>

      {/* ── Mini force graph ──────────────────────────────────────────────── */}
      {showMini && spoShape && (
        <div style={{
          padding: '0.875rem',
          borderBottom: '1px solid var(--color-border)',
          background: 'var(--color-bg-canvas)',
          display: 'flex', justifyContent: 'center',
        }}>
          <MiniGraph
            subj={spoShape.subj}
            pred={spoShape.pred}
            obj={spoShape.obj}
            rows={result.rows}
          />
        </div>
      )}

      {/* ── Table view ────────────────────────────────────────────────────── */}
      {tab === 'table' && (
        <div style={{ overflowX: 'auto' }}>
          <table style={{
            width: '100%', borderCollapse: 'collapse',
            fontSize: '0.8125rem',
          }}>
            <thead>
              <tr>
                {result.columns.map((col) => (
                  <th
                    key={col}
                    style={{
                      padding: '0.5rem 0.875rem',
                      background: 'var(--color-bg-elevated)',
                      borderBottom: '1px solid var(--color-border)',
                      color: 'var(--color-text-secondary)',
                      fontSize: '0.6875rem', fontWeight: 600,
                      letterSpacing: '0.06em', textTransform: 'uppercase',
                      textAlign: 'left', whiteSpace: 'nowrap',
                    }}
                  >
                    ?{col}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {result.rows.map((row, i) => (
                <tr
                  key={i}
                  style={{
                    background: i % 2 === 0 ? 'transparent' : 'var(--color-bg-elevated)',
                  }}
                >
                  {result.columns.map((col) => (
                    <td
                      key={col}
                      style={{
                        padding: '0.4rem 0.875rem',
                        borderBottom: '1px solid var(--color-border-subtle)',
                        color: 'var(--color-text-primary)',
                        maxWidth: '28rem',
                        verticalAlign: 'top',
                      }}
                    >
                      <UriCell
                        value={row[col] ?? null}
                        novelId={novelId}
                        graphNodeIds={graphNodeIds}
                      />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* ── Raw JSON view ─────────────────────────────────────────────────── */}
      {tab === 'json' && (
        <pre style={{
          margin: 0,
          padding: '0.875rem',
          fontSize: '0.75rem',
          fontFamily: '"SF Mono", ui-monospace, monospace',
          color: 'var(--color-text-secondary)',
          background: 'var(--color-bg-canvas)',
          overflowX: 'auto',
          lineHeight: 1.6,
        }}>
          {JSON.stringify(result, null, 2)}
        </pre>
      )}
    </div>
  )
}
