/**
 * ExploreLayout  /explore/:novelId
 *
 * Persistent shell for graph / timeline / SPARQL sub-views.
 * View tabs live in AppHeader (centred in the bar); there is no separate nav row.
 * Route changes trigger a 220ms crossfade via the view-enter keyframe.
 *
 * Stores:  novelStore (setActiveNovelId), graphStore (via useGraphData)
 * Hooks:   useGraphData — fetches graph JSON and hydrates graphStore on mount
 * Navigate: ← /upload  on missing novelId
 */

import { useEffect } from 'react'
import { Outlet, useParams, useNavigate, useLocation } from 'react-router-dom'
import { useNovelStore } from '@/stores'
import AppHeader from '@/components/layout/Header'
import { useGraphData } from '@/hooks/useGraph'

// ── Loading overlay ───────────────────────────────────────────────────────────

function GraphLoadingOverlay() {
  return (
    <div
      style={{
        position: 'absolute',
        inset: 0,
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        gap: '1.5rem',
        background: 'var(--color-bg-base)',
        zIndex: 10,
      }}
    >
      <div className="loading-constellation" aria-hidden>
        <span /><span /><span /><span /><span />
      </div>
      <div style={{ textAlign: 'center', maxWidth: '20rem' }}>
        <p style={{
          fontFamily: 'var(--font-serif)',
          fontStyle: 'italic',
          fontSize: '1rem',
          color: 'var(--color-text-secondary)',
          margin: '0 0 0.375rem',
        }}>
          Mapping the narrative…
        </p>
        <p style={{
          fontSize: '0.75rem',
          color: 'var(--color-text-muted)',
          margin: 0,
          lineHeight: 1.6,
        }}>
          Loading entities and relationships
        </p>
      </div>
    </div>
  )
}

// ── Error overlay ─────────────────────────────────────────────────────────────

function GraphErrorOverlay() {
  return (
    <div
      style={{
        position: 'absolute',
        inset: 0,
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        gap: '0.75rem',
        background: 'var(--color-bg-base)',
        zIndex: 10,
      }}
    >
      <span style={{ fontSize: '1.75rem', opacity: 0.3 }}>⚠</span>
      <p style={{ color: 'var(--color-danger)', fontSize: '0.875rem', margin: 0, textAlign: 'center' }}>
        Could not load the graph.
      </p>
      <p style={{ color: 'var(--color-text-muted)', fontSize: '0.75rem', margin: 0, textAlign: 'center' }}>
        Is this novel fully processed?
      </p>
    </div>
  )
}

// ── Main layout ───────────────────────────────────────────────────────────────

export default function ExploreLayout() {
  const { novelId }      = useParams<{ novelId: string }>()
  const navigate         = useNavigate()
  const location         = useLocation()
  const setActiveNovelId = useNovelStore((s) => s.setActiveNovelId)

  useEffect(() => {
    if (novelId) setActiveNovelId(novelId)
    return () => setActiveNovelId(null)
  }, [novelId, setActiveNovelId])

  const { isLoading, isError } = useGraphData(novelId ?? '')

  if (!novelId) {
    navigate('/upload', { replace: true })
    return null
  }

  return (
    <div style={{ height: '100%', display: 'flex', flexDirection: 'column', overflow: 'hidden' }}>

      {/* Header: wordmark · title — Graph·Timeline·SPARQL — 2D/3D New */}
      <AppHeader novelId={novelId} />

      {/* Sub-view area */}
      <div style={{ flex: 1, overflow: 'hidden', position: 'relative' }}>
        {isLoading && <GraphLoadingOverlay />}
        {isError && !isLoading && <GraphErrorOverlay />}

        {/* key on pathname → React unmounts/remounts → view-enter animation fires */}
        <main
          key={location.pathname}
          style={{
            height: '100%',
            overflow: 'hidden',
            position: 'relative',
            animation: 'view-enter 220ms ease both',
          }}
        >
          <Outlet />
        </main>
      </div>
    </div>
  )
}
