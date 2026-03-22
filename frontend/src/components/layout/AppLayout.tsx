/**
 * AppLayout — legacy layout shell, kept for backwards compatibility.
 *
 * The primary explore layout is now ExploreLayout (pages/ExploreLayout.tsx).
 * This component is no longer rendered by the router but is kept so that
 * existing imports in older files do not break.
 */

import type { FC } from 'react'

const AppLayout: FC = () => {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      <p style={{ padding: '2rem', color: 'var(--color-text-muted)' }}>
        AppLayout is deprecated — use ExploreLayout via the router.
      </p>
    </div>
  )
}

export default AppLayout
