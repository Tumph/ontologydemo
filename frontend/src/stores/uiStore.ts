/**
 * UI state Zustand store.
 *
 * Holds presentation-only state that doesn't belong in the domain stores:
 *  - Active view mode: '2d' | '3d'
 *  - Sidebar open/closed state
 *  - Active panel: 'upload' | 'detail' | 'sparql' | 'timeline' | null
 *  - Global loading and error states for the top-level layout
 */

import { create } from 'zustand'

export type ViewMode = '2d' | '3d'
export type ActivePanel = 'upload' | 'detail' | 'sparql' | 'timeline' | null

interface UiState {
  viewMode: ViewMode
  sidebarOpen: boolean
  activePanel: ActivePanel

  // Actions
  setViewMode: (mode: ViewMode) => void
  toggleSidebar: () => void
  setSidebarOpen: (open: boolean) => void
  setActivePanel: (panel: ActivePanel) => void
}

export const useUiStore = create<UiState>((set) => ({
  viewMode: '2d',
  sidebarOpen: true,
  activePanel: 'upload',

  setViewMode(mode) {
    set({ viewMode: mode })
  },

  toggleSidebar() {
    set((state) => ({ sidebarOpen: !state.sidebarOpen }))
  },

  setSidebarOpen(open) {
    set({ sidebarOpen: open })
  },

  setActivePanel(panel) {
    set({ activePanel: panel })
  },
}))
