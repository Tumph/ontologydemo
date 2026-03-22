/**
 * QueryLibrary
 *
 * Left-column panel listing named queries from GET /api/v1/sparql/library.
 * Each query card shows its name and description. Queries with parameters
 * expose labelled input fields; clicking "Load →" substitutes the current
 * parameter values into the SPARQL template and writes to the editor.
 *
 * A collapsible "History" section shows the last 20 executed queries.
 *
 * Stores: sparqlStore (queryLibrary, libraryLoaded, queryHistory,
 *                      currentQuery, setCurrentQuery)
 * Hooks:  useSparqlLibrary (loads library into store on first mount)
 */

import { useState, useCallback } from 'react'
import { useSparqlStore }         from '@/stores'
import { useSparqlLibrary }       from '@/hooks'
import type { NamedQuery }        from '@/types/api'

// ── Query card ────────────────────────────────────────────────────────────────

function QueryCard({
  query,
  isActive,
  onLoad,
}: {
  query:    NamedQuery
  isActive: boolean
  onLoad:   (sparql: string) => void
}) {
  const hasParams  = query.parameters.length > 0
  const [expanded, setExpanded] = useState(false)
  const [params, setParams] = useState<Record<string, string>>(() =>
    Object.fromEntries(query.parameters.map((p) => [p, ''])),
  )

  const handleLoad = useCallback(() => {
    let sparql = query.sparql
    for (const [param, value] of Object.entries(params)) {
      sparql = sparql.replace(
        new RegExp(`\\{${param}\\}`, 'g'),
        value.trim() || `"# replace with ${param}"`,
      )
    }
    onLoad(sparql)
  }, [query.sparql, params, onLoad])

  return (
    <div style={{
      borderBottom: '1px solid var(--color-border-subtle)',
      background: isActive ? 'var(--color-accent-muted)' : 'transparent',
      transition: 'background 120ms',
    }}>
      {/* ── Card header ─────────────────────────────────────────────────── */}
      <div style={{
        padding: '0.625rem 0.75rem 0 0.75rem',
        display: 'flex', alignItems: 'flex-start', gap: '0.375rem',
      }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{
            fontSize: '0.8125rem', fontWeight: 600,
            color: isActive ? 'var(--color-accent)' : 'var(--color-text-primary)',
            marginBottom: '0.2rem',
          }}>
            {query.name}
          </div>
          <div style={{
            fontSize: '0.6875rem', color: 'var(--color-text-muted)', lineHeight: 1.45,
          }}>
            {query.description}
          </div>
        </div>

        {/* Expand toggle (only when parameters exist) */}
        {hasParams && (
          <button
            onClick={() => setExpanded((e) => !e)}
            title={expanded ? 'Hide parameters' : 'Show parameters'}
            style={{
              flexShrink: 0, background: 'none', border: 'none',
              color: 'var(--color-text-muted)', cursor: 'pointer',
              fontSize: '0.75rem', padding: '0.125rem 0', lineHeight: 1,
            }}
          >
            {expanded ? '▲' : '▼'}
          </button>
        )}
      </div>

      {/* ── Parameter inputs ─────────────────────────────────────────────── */}
      {expanded && hasParams && (
        <div style={{
          padding: '0.5rem 0.75rem 0',
          display: 'flex', flexDirection: 'column', gap: '0.375rem',
        }}>
          {query.parameters.map((param) => (
            <div key={param}>
              <div style={{
                fontSize: '0.5625rem', fontWeight: 600, letterSpacing: '0.08em',
                color: 'var(--color-text-muted)', textTransform: 'uppercase',
                marginBottom: '0.15rem',
              }}>
                {param.replace(/_/g, ' ')}
              </div>
              <input
                value={params[param] ?? ''}
                onChange={(e) => setParams((prev) => ({ ...prev, [param]: e.target.value }))}
                placeholder={`Enter ${param.replace(/_/g, ' ')}…`}
                style={{
                  width: '100%', padding: '0.25rem 0.4rem',
                  background: 'var(--color-bg-elevated)',
                  border: '1px solid var(--color-border)',
                  borderRadius: '0.25rem',
                  color: 'var(--color-text-primary)',
                  fontSize: '0.75rem', outline: 'none',
                  boxSizing: 'border-box',
                  fontFamily: 'inherit',
                }}
              />
            </div>
          ))}
        </div>
      )}

      {/* ── Load button ─────────────────────────────────────────────────── */}
      <div style={{ padding: '0.5rem 0.75rem' }}>
        <button
          onClick={handleLoad}
          style={{
            width: '100%', padding: '0.25rem 0',
            background: 'transparent',
            border: `1px solid ${isActive ? 'var(--color-accent)' : 'var(--color-border)'}`,
            borderRadius: '0.25rem', cursor: 'pointer',
            fontSize: '0.6875rem', fontWeight: 500,
            color: isActive ? 'var(--color-accent)' : 'var(--color-text-secondary)',
            transition: 'all 120ms',
          }}
        >
          Load →
        </button>
      </div>
    </div>
  )
}

// ── History entry ─────────────────────────────────────────────────────────────

function HistoryEntry({
  query,
  onLoad,
}: {
  query:  string
  onLoad: (q: string) => void
}) {
  // Show first non-comment, non-empty line as the preview
  const preview = query.split('\n').find((l) => l.trim() && !l.trim().startsWith('#')) ?? query
  return (
    <div
      role="button"
      onClick={() => onLoad(query)}
      style={{
        padding: '0.375rem 0.75rem',
        borderBottom: '1px solid var(--color-border-subtle)',
        cursor: 'pointer',
        fontSize: '0.6875rem',
        color: 'var(--color-text-secondary)',
        fontFamily: '"SF Mono", ui-monospace, monospace',
        overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
        transition: 'background 120ms',
      }}
      onMouseEnter={(e) => { (e.currentTarget as HTMLDivElement).style.background = 'var(--color-bg-elevated)' }}
      onMouseLeave={(e) => { (e.currentTarget as HTMLDivElement).style.background = 'transparent' }}
    >
      {preview.slice(0, 80)}
    </div>
  )
}

// ── Main component ────────────────────────────────────────────────────────────

export default function QueryLibrary() {
  const queryLibrary    = useSparqlStore((s) => s.queryLibrary)
  const queryHistory    = useSparqlStore((s) => s.queryHistory)
  const setCurrentQuery = useSparqlStore((s) => s.setCurrentQuery)

  const [activeSlug, setActiveSlug]   = useState<string | null>(null)
  const [historyOpen, setHistoryOpen] = useState(false)

  // Loads the library from the API into sparqlStore (no-op if already loaded)
  useSparqlLibrary()

  const handleLoad = useCallback((slug: string, sparql: string) => {
    setCurrentQuery(sparql)
    setActiveSlug(slug)
  }, [setCurrentQuery])

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>

      {/* ── Section header ───────────────────────────────────────────────── */}
      <div style={{
        padding: '0.625rem 0.75rem',
        borderBottom: '1px solid var(--color-border)',
        flexShrink: 0,
      }}>
        <div style={{
          fontSize: '0.5625rem', fontWeight: 700, letterSpacing: '0.1em',
          color: 'var(--color-text-muted)', textTransform: 'uppercase',
        }}>
          Query Library
        </div>
      </div>

      {/* ── Library cards ────────────────────────────────────────────────── */}
      <div style={{ flex: 1, overflowY: 'auto' }}>

        {queryLibrary.length === 0 ? (
          <div style={{
            padding: '1.25rem 0.75rem',
            fontSize: '0.75rem', color: 'var(--color-text-muted)',
            textAlign: 'center',
          }}>
            Loading…
          </div>
        ) : (
          queryLibrary.map((q) => (
            <QueryCard
              key={q.slug}
              query={q}
              isActive={q.slug === activeSlug}
              onLoad={(sparql) => handleLoad(q.slug, sparql)}
            />
          ))
        )}

        {/* ── History ────────────────────────────────────────────────────── */}
        {queryHistory.length > 0 && (
          <div style={{ borderTop: '1px solid var(--color-border)', marginTop: '0.25rem' }}>
            <button
              onClick={() => setHistoryOpen((h) => !h)}
              style={{
                width: '100%', padding: '0.5rem 0.75rem',
                display: 'flex', alignItems: 'center', justifyContent: 'space-between',
                background: 'none', border: 'none', cursor: 'pointer',
                fontSize: '0.5625rem', fontWeight: 700, letterSpacing: '0.1em',
                color: 'var(--color-text-muted)', textTransform: 'uppercase',
              }}
            >
              History ({queryHistory.length})
              <span style={{ fontSize: '0.625rem' }}>{historyOpen ? '▲' : '▼'}</span>
            </button>

            {historyOpen && queryHistory.map((q, idx) => (
              <HistoryEntry
                key={idx}
                query={q}
                onLoad={(loaded) => { setCurrentQuery(loaded); setActiveSlug(null) }}
              />
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
