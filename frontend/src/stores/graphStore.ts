/**
 * Graph Zustand store.
 *
 * Single source of truth for:
 *   - Raw graph data (GraphData from /graph/{id})
 *   - Selected node / edge (drives the detail panel)
 *   - View mode: '2d' | '3d'
 *   - Active filters (node groups, edge types, chapter range, importance threshold, theme tags)
 *   - Derived filtered graph (recomputed whenever data or filters change)
 *
 * Components connect to this store; they never store their own graph state.
 */

import { create } from 'zustand'
import type { GraphData, GraphEdge, GraphNode, GraphStats } from '@/types/graph'
import type { OntologyNodeGroup, ObjectPropertyName } from '@/types/enums'
import { ALL_NODE_GROUPS } from '@/types/enums'

// ── Filter types ──────────────────────────────────────────────────────────────

export type ViewMode = '2d' | '3d'

export interface GraphFilters {
  /** Node groups to SHOW — empty set = show all */
  nodeGroups: Set<OntologyNodeGroup>
  /** Edge types (ObjectPropertyName) to SHOW — empty set = show all */
  edgeTypes: Set<ObjectPropertyName>
  /** Chapter range [min, max] to show events from — null = no filter */
  chapterRange: [number, number] | null
  /** Minimum importance_score for Event nodes — 0 = no filter */
  importanceThreshold: number
  /** Theme IDs to highlight (nodes that embody these themes) */
  themeTags: string[]
}

const DEFAULT_FILTERS: GraphFilters = {
  nodeGroups: new Set(ALL_NODE_GROUPS), // all groups enabled by default
  edgeTypes: new Set(),                 // empty = show all edge types
  chapterRange: null,
  importanceThreshold: 0,
  themeTags: [],
}

// ── Derived filter logic ──────────────────────────────────────────────────────

function applyFilters(
  data: GraphData | null,
  filters: GraphFilters,
): { filteredNodes: GraphNode[]; filteredEdges: GraphEdge[] } {
  if (!data) return { filteredNodes: [], filteredEdges: [] }

  let nodes = data.nodes

  // Node group filter
  if (filters.nodeGroups.size > 0 && filters.nodeGroups.size < ALL_NODE_GROUPS.length) {
    nodes = nodes.filter((n) => filters.nodeGroups.has(n.group as OntologyNodeGroup))
  }

  // Importance threshold (applies to Event nodes only)
  if (filters.importanceThreshold > 0) {
    nodes = nodes.filter((n) => {
      if (n.group !== 'Event') return true
      const score = n.properties?.importanceScore
      return score == null || Number(score) >= filters.importanceThreshold
    })
  }

  // Chapter range (applies to Event nodes only)
  if (filters.chapterRange) {
    const [min, max] = filters.chapterRange
    nodes = nodes.filter((n) => {
      if (n.group !== 'Event') return true
      const ch = n.properties?.chapter
      if (ch == null) return true
      const chNum = Number(ch)
      return chNum >= min && chNum <= max
    })
  }

  // Theme tag filter — keep nodes that embody any of the selected themes
  if (filters.themeTags.length > 0) {
    const themeSet = new Set(filters.themeTags)
    nodes = nodes.filter((n) => {
      if (n.group !== 'Event' && n.group !== 'Character') return true
      // embodies_themes is stored in properties as a JSON-serialised list
      const themes = n.properties?.embodies_themes
      if (!Array.isArray(themes)) return false
      return (themes as string[]).some((t) => themeSet.has(t))
    })
  }

  const visibleIds = new Set(nodes.map((n) => n.id))

  let edges = data.edges.filter(
    (e) => visibleIds.has(e.source) && visibleIds.has(e.target),
  )

  // Edge type filter
  if (filters.edgeTypes.size > 0) {
    edges = edges.filter((e) => filters.edgeTypes.has(e.type as ObjectPropertyName))
  }

  return { filteredNodes: nodes, filteredEdges: edges }
}

// ── Store ─────────────────────────────────────────────────────────────────────

interface GraphStoreState {
  // Raw API data
  graphData: GraphData | null
  stats: GraphStats | null

  // Selection state (mutually exclusive — only one at a time)
  selectedNodeId: string | null
  selectedEdgeId: string | null

  // Visualisation mode
  viewMode: ViewMode

  // Sidebar visibility (managed here so graph canvas knows to adjust width)
  sidebarOpen: boolean
  // Detail panel (right) — auto-opens on selection
  detailPanelOpen: boolean

  // Active filters
  filters: GraphFilters

  // Derived — recomputed on every data/filter change
  filteredNodes: GraphNode[]
  filteredEdges: GraphEdge[]

  // Actions
  setGraphData: (data: GraphData) => void
  setStats: (stats: GraphStats) => void
  selectNode: (nodeId: string | null) => void
  selectEdge: (edgeId: string | null) => void
  setViewMode: (mode: ViewMode) => void
  toggleSidebar: () => void
  setSidebarOpen: (open: boolean) => void
  toggleDetailPanel: () => void
  setDetailPanelOpen: (open: boolean) => void
  setNodeGroupFilter: (groups: Set<OntologyNodeGroup>) => void
  toggleNodeGroup: (group: OntologyNodeGroup) => void
  setEdgeTypeFilter: (types: Set<ObjectPropertyName>) => void
  toggleEdgeType: (type: ObjectPropertyName) => void
  setChapterRange: (range: [number, number] | null) => void
  setImportanceThreshold: (threshold: number) => void
  setThemeTags: (tags: string[]) => void
  clearFilters: () => void
  reset: () => void
}

export const useGraphStore = create<GraphStoreState>((set, get) => ({
  graphData: null,
  stats: null,
  selectedNodeId: null,
  selectedEdgeId: null,
  viewMode: '3d',
  sidebarOpen: true,
  detailPanelOpen: false,
  filters: DEFAULT_FILTERS,
  filteredNodes: [],
  filteredEdges: [],

  setGraphData(data) {
    const { filteredNodes, filteredEdges } = applyFilters(data, get().filters)
    set({ graphData: data, filteredNodes, filteredEdges })
  },

  setStats(stats) {
    set({ stats })
  },

  selectNode(nodeId) {
    set({
      selectedNodeId: nodeId,
      selectedEdgeId: null,
      ...(nodeId !== null ? { detailPanelOpen: true } : {}),
    })
  },

  selectEdge(edgeId) {
    set({
      selectedEdgeId: edgeId,
      selectedNodeId: null,
      ...(edgeId !== null ? { detailPanelOpen: true } : {}),
    })
  },

  setViewMode(mode) {
    set({ viewMode: mode })
  },

  toggleSidebar() {
    set((s) => ({ sidebarOpen: !s.sidebarOpen }))
  },

  setSidebarOpen(open) {
    set({ sidebarOpen: open })
  },

  toggleDetailPanel() {
    set((s) => ({ detailPanelOpen: !s.detailPanelOpen }))
  },

  setDetailPanelOpen(open) {
    set({ detailPanelOpen: open })
  },

  setNodeGroupFilter(groups) {
    const filters = { ...get().filters, nodeGroups: groups }
    const { filteredNodes, filteredEdges } = applyFilters(get().graphData, filters)
    set({ filters, filteredNodes, filteredEdges })
  },

  toggleNodeGroup(group) {
    const groups = new Set(get().filters.nodeGroups)
    if (groups.has(group)) groups.delete(group)
    else groups.add(group)
    get().setNodeGroupFilter(groups)
  },

  setEdgeTypeFilter(types) {
    const filters = { ...get().filters, edgeTypes: types }
    const { filteredNodes, filteredEdges } = applyFilters(get().graphData, filters)
    set({ filters, filteredNodes, filteredEdges })
  },

  toggleEdgeType(type) {
    const types = new Set(get().filters.edgeTypes)
    if (types.has(type)) types.delete(type)
    else types.add(type)
    get().setEdgeTypeFilter(types)
  },

  setChapterRange(range) {
    const filters = { ...get().filters, chapterRange: range }
    const { filteredNodes, filteredEdges } = applyFilters(get().graphData, filters)
    set({ filters, filteredNodes, filteredEdges })
  },

  setImportanceThreshold(threshold) {
    const filters = { ...get().filters, importanceThreshold: threshold }
    const { filteredNodes, filteredEdges } = applyFilters(get().graphData, filters)
    set({ filters, filteredNodes, filteredEdges })
  },

  setThemeTags(tags) {
    const filters = { ...get().filters, themeTags: tags }
    const { filteredNodes, filteredEdges } = applyFilters(get().graphData, filters)
    set({ filters, filteredNodes, filteredEdges })
  },

  clearFilters() {
    const { filteredNodes, filteredEdges } = applyFilters(get().graphData, DEFAULT_FILTERS)
    set({ filters: DEFAULT_FILTERS, filteredNodes, filteredEdges })
  },

  reset() {
    set({
      graphData: null,
      stats: null,
      selectedNodeId: null,
      selectedEdgeId: null,
      filters: DEFAULT_FILTERS,
      filteredNodes: [],
      filteredEdges: [],
    })
  },
}))

// ── Selectors ─────────────────────────────────────────────────────────────────

export const selectSelectedNode = (s: GraphStoreState): GraphNode | null =>
  s.selectedNodeId ? (s.filteredNodes.find((n) => n.id === s.selectedNodeId) ?? null) : null

export const selectSelectedEdge = (s: GraphStoreState): GraphEdge | null =>
  s.selectedEdgeId ? (s.filteredEdges.find((e) => e.id === s.selectedEdgeId) ?? null) : null
