/**
 * Novel Zustand store.
 *
 * Tracks every uploaded novel's metadata and processing state.
 * The store is the single source of truth for:
 *   - Which novel is currently active (drives graph / timeline / sparql queries)
 *   - Cached list of NovelSummary objects (synced by TanStack Query)
 *   - Live processing progress from the WebSocket stream
 *
 * TanStack Query (useNovel.ts hooks) feeds this store on data load.
 * The WebSocket hook (useNovelProgress) feeds processingProgress and progressLog.
 */

import { create } from 'zustand'
import type { NovelSummary, ProcessingStatusResponse } from '@/types/api'
import type { WsProgressMessage } from '@/types/ws'

// ── Types ─────────────────────────────────────────────────────────────────────

export interface ProgressLogEntry {
  timestamp: number
  stage: string
  message: string
  chapter: number | null
  chapters_done: number
  total_chapters: number
  entity_counts: Record<string, number>
  elapsed_ms: number
}

interface NovelStoreState {
  // Currently active novel (set when the user opens the explore view)
  activeNovelId: string | null

  // Cached novel list — keyed by novel_id for O(1) lookup
  novels: Record<string, NovelSummary>

  // Latest polling result for the active novel (from GET /status)
  processingStatus: ProcessingStatusResponse | null

  // Ordered log of WsProgressMessage events for the active novel
  progressLog: ProgressLogEntry[]

  // WebSocket connection state
  wsConnected: boolean
  wsReconnecting: boolean

  // Actions
  setActiveNovelId: (id: string | null) => void
  setNovels: (novels: NovelSummary[]) => void
  upsertNovel: (novel: NovelSummary) => void
  removeNovel: (novelId: string) => void
  setProcessingStatus: (status: ProcessingStatusResponse | null) => void
  appendProgressEvent: (event: WsProgressMessage) => void
  clearProgressLog: () => void
  setWsConnected: (connected: boolean) => void
  setWsReconnecting: (reconnecting: boolean) => void
}

// ── Store ─────────────────────────────────────────────────────────────────────

export const useNovelStore = create<NovelStoreState>((set) => ({
  activeNovelId: null,
  novels: {},
  processingStatus: null,
  progressLog: [],
  wsConnected: false,
  wsReconnecting: false,

  setActiveNovelId(id) {
    // Clear progress log when switching novels
    set({ activeNovelId: id, processingStatus: null, progressLog: [] })
  },

  setNovels(novels) {
    const map: Record<string, NovelSummary> = {}
    for (const n of novels) map[n.novel_id] = n
    set({ novels: map })
  },

  upsertNovel(novel) {
    set((state) => ({
      novels: { ...state.novels, [novel.novel_id]: novel },
    }))
  },

  removeNovel(novelId) {
    set((state) => {
      const updated = { ...state.novels }
      delete updated[novelId]
      return {
        novels: updated,
        activeNovelId: state.activeNovelId === novelId ? null : state.activeNovelId,
      }
    })
  },

  setProcessingStatus(status) {
    set({ processingStatus: status })
  },

  appendProgressEvent(event) {
    const entry: ProgressLogEntry = {
      timestamp: Date.now(),
      stage: event.step,
      message: event.message,
      chapter: event.chapter,
      chapters_done: event.chapters_done,
      total_chapters: event.total_chapters,
      entity_counts: event.entity_counts,
      elapsed_ms: event.elapsed_ms,
    }
    set((state) => ({
      progressLog: [...state.progressLog, entry],
    }))
  },

  clearProgressLog() {
    set({ progressLog: [] })
  },

  setWsConnected(connected) {
    set({ wsConnected: connected })
  },

  setWsReconnecting(reconnecting) {
    set({ wsReconnecting: reconnecting })
  },
}))

// ── Selectors ─────────────────────────────────────────────────────────────────

/** All novels as a sorted array (most recently added first). */
export const selectNovelList = (state: NovelStoreState): NovelSummary[] =>
  Object.values(state.novels)

/** The active novel summary, or null. */
export const selectActiveNovel = (state: NovelStoreState): NovelSummary | null =>
  state.activeNovelId ? (state.novels[state.activeNovelId] ?? null) : null
