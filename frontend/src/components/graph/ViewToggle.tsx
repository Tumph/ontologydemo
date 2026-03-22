/**
 * ViewToggle
 *
 * Segmented 2D / 3D button rendered in AppHeader.
 * Writes viewMode to graphStore.
 *
 * Stores: graphStore (viewMode, setViewMode)
 */

import { useGraphStore } from '@/stores'

export default function ViewToggle() {
  const viewMode    = useGraphStore((s) => s.viewMode)
  const setViewMode = useGraphStore((s) => s.setViewMode)

  return (
    <div
      role="group"
      aria-label="Graph view mode"
      style={{
        display: 'flex',
        background: 'var(--color-bg-elevated)',
        border: '1px solid var(--color-border)',
        borderRadius: '0.375rem',
        overflow: 'hidden',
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
              padding: '0.25rem 0.625rem',
              border: 'none',
              background: active ? 'var(--color-accent-muted)' : 'transparent',
              color: active ? 'var(--color-accent)' : 'var(--color-text-secondary)',
              fontWeight: active ? 600 : 400,
              fontSize: '0.8125rem',
              cursor: 'pointer',
              transition: 'background 150ms, color 150ms',
              letterSpacing: '0.02em',
            }}
          >
            {mode.toUpperCase()}
          </button>
        )
      })}
    </div>
  )
}
