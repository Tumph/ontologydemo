/**
 * GraphControls
 *
 * Floating overlay on the graph canvas with:
 *   - Zoom-to-fit button (calls ref on Graph2DCanvas / Graph3DCanvas)
 *   - Reset camera button
 *   - Export PNG button
 *   - Sidebar open/close toggle
 *
 * Stores: graphStore (toggleSidebar, sidebarOpen)
 */

import { Placeholder } from '@/components/common/Placeholder'
import { useGraphStore } from '@/stores'

export default function GraphControls() {
  const sidebarOpen = useGraphStore((s) => s.sidebarOpen)

  return (
    <div
      style={{
        position: 'absolute',
        top: '0.75rem',
        right: '0.75rem',
        zIndex: 10,
      }}
    >
      <Placeholder
        name="GraphControls"
        stores={['graphStore']}
        description="Floating overlay: zoom-to-fit, reset camera, export PNG, sidebar toggle."
        props={{ sidebarOpen }}
      />
    </div>
  )
}
