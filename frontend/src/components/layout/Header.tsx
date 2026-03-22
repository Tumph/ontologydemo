/**
 * AppHeader
 *
 * Top navigation bar for the explore view. Single horizontal strip:
 *
 *   LEFT  ─ literary serif wordmark + italic novel title breadcrumb
 *   CENTER — view tabs: Graph · Timeline · SPARQL  (absolutely centred)
 *   RIGHT  ─ compact 2D/3D toggle (graph view only) + "New Novel" button
 *
 * The sidebar toggle has been removed from the header; each view manages its
 * own collapse tabs (GraphView has CollapseTab buttons on panel inner edges).
 *
 * Stores: novelStore (selectActiveNovel), graphStore (viewMode, setViewMode)
 *
 * Props:
 *   novelId — the currently open novel (passed from ExploreLayout)
 */

import { Link, NavLink, useLocation } from 'react-router-dom'
import { useNovelStore, useGraphStore, selectActiveNovel } from '@/stores'

interface AppHeaderProps {
  novelId?: string
}

// ── Compact 2D/3D toggle ──────────────────────────────────────────────────────

function CompactViewToggle() {
  const viewMode    = useGraphStore((s) => s.viewMode)
  const setViewMode = useGraphStore((s) => s.setViewMode)

  return (
    <div
      role="group"
      aria-label="Graph dimension"
      style={{
        display: 'flex',
        background: 'var(--color-bg-elevated)',
        border: '1px solid var(--color-border)',
        borderRadius: '0.3rem',
        overflow: 'hidden',
        flexShrink: 0,
      }}
    >
      {(['2d', '3d'] as const).map((mode) => {
        const active = viewMode === mode
        return (
          <button
            key={mode}
            onClick={() => setViewMode(mode)}
            aria-pressed={active}
            style={{
              padding: '0.2rem 0.55rem',
              border: 'none',
              background: active ? 'var(--color-accent-muted)' : 'transparent',
              color: active ? 'var(--color-accent-hover)' : 'var(--color-text-muted)',
              fontWeight: active ? 600 : 400,
              fontSize: '0.6875rem',
              cursor: 'pointer',
              transition: 'background 150ms, color 150ms',
              letterSpacing: '0.04em',
            }}
          >
            {mode.toUpperCase()}
          </button>
        )
      })}
    </div>
  )
}

// ── Main header ───────────────────────────────────────────────────────────────

export default function AppHeader({ novelId }: AppHeaderProps) {
  const activeNovel = useNovelStore(selectActiveNovel)
  const location    = useLocation()
  const isGraphView = location.pathname.endsWith('/graph')

  const title = activeNovel?.title ?? activeNovel?.novel_id ?? null

  return (
    <header className="app-header">

      {/* ── LEFT: wordmark + novel title ─────────────────────────────────── */}
      <div style={{
        display: 'flex',
        alignItems: 'center',
        gap: '0.625rem',
        zIndex: 1,
        minWidth: 0,
        flexShrink: 1,
      }}>
        <Link to="/upload" className="app-wordmark" aria-label="NarrativeGraph — home">
          <span className="app-wordmark-narrative">Narrative</span>
          <span className="app-wordmark-graph">Graph</span>
        </Link>

        {title && (
          <>
            <span style={{
              color: 'var(--color-border)',
              fontSize: '1rem',
              flexShrink: 0,
              userSelect: 'none',
              lineHeight: 1,
            }}>
              ·
            </span>
            <span
              title={title}
              style={{
                fontFamily: 'var(--font-serif)',
                fontStyle: 'italic',
                fontSize: '0.875rem',
                fontWeight: 400,
                color: 'var(--color-text-muted)',
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
                maxWidth: '16rem',
              }}
            >
              {title}
            </span>
          </>
        )}
      </div>

      {/* ── CENTER: view tabs — absolutely centred ───────────────────────── */}
      {novelId && (
        <nav className="view-tabs" aria-label="Exploration views">
          {([
            { to: 'graph',    label: 'Graph'    },
            { to: 'timeline', label: 'Timeline' },
            { to: 'sparql',   label: 'SPARQL'   },
          ] as const).map(({ to, label }) => (
            <NavLink
              key={to}
              to={`/explore/${novelId}/${to}`}
              className={({ isActive }) => `view-tab${isActive ? ' active' : ''}`}
            >
              {label}
            </NavLink>
          ))}
        </nav>
      )}

      {/* ── RIGHT: dimension toggle + new novel ─────────────────────────── */}
      <div style={{
        display: 'flex',
        alignItems: 'center',
        gap: '0.5rem',
        marginLeft: 'auto',
        zIndex: 1,
        flexShrink: 0,
      }}>
        {/* 2D/3D toggle — only meaningful on the graph view */}
        {novelId && isGraphView && <CompactViewToggle />}

        {/* New Novel */}
        <Link
          to="/upload"
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: '0.325rem',
            padding: '0.275rem 0.7rem',
            border: '1px solid var(--color-border)',
            borderRadius: '0.3rem',
            background: 'transparent',
            color: 'var(--color-text-muted)',
            fontSize: '0.75rem',
            fontWeight: 500,
            transition: 'color 150ms, border-color 150ms, background 150ms',
            whiteSpace: 'nowrap',
            textDecoration: 'none',
          }}
          onMouseEnter={(e) => {
            const el = e.currentTarget as HTMLAnchorElement
            el.style.color = 'var(--color-text-secondary)'
            el.style.borderColor = 'var(--color-accent-muted)'
            el.style.background = 'var(--color-bg-elevated)'
          }}
          onMouseLeave={(e) => {
            const el = e.currentTarget as HTMLAnchorElement
            el.style.color = 'var(--color-text-muted)'
            el.style.borderColor = 'var(--color-border)'
            el.style.background = 'transparent'
          }}
        >
          <svg
            width="7" height="7" viewBox="0 0 8 8"
            fill="currentColor" aria-hidden
            style={{ flexShrink: 0 }}
          >
            <polygon points="4,0 8,4 4,8 0,4" />
          </svg>
          New Novel
        </Link>
      </div>
    </header>
  )
}
