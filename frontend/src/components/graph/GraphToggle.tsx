/**
 * GraphToggle component.
 *
 * A segmented control button that switches the active view between the 2D and
 * 3D renderers.  Reads/writes viewMode from uiStore.
 */

import type { FC } from 'react'
import { useUiStore } from '@/stores/uiStore'
import type { ViewMode } from '@/stores/uiStore'

const GraphToggle: FC = () => {
  const viewMode = useUiStore((s) => s.viewMode)
  const setViewMode = useUiStore((s) => s.setViewMode)

  const modes: ViewMode[] = ['2d', '3d']

  return (
    <div className="graph-toggle" role="group" aria-label="Graph view mode">
      {modes.map((mode) => (
        <button
          key={mode}
          onClick={() => setViewMode(mode)}
          aria-pressed={viewMode === mode}
          className={viewMode === mode ? 'active' : ''}
        >
          {mode.toUpperCase()}
        </button>
      ))}
    </div>
  )
}

export default GraphToggle
