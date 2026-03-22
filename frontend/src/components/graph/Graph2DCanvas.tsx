/**
 * Graph2DCanvas — D3-force directed graph rendered to SVG.
 *
 * Architecture:
 *   React manages the outer shell (container div, toolbar state, progressive-load
 *   state) but D3 owns the SVG DOM entirely. On each simulation tick D3 writes
 *   node positions directly to SVG attributes without going through React, keeping
 *   60 fps even for 500+ nodes.
 *
 * Features:
 *   - Force simulation: charge repulsion, link spring, collision, weak centering
 *   - Progressive loading: characters + top-N events by importance; Load-More
 *   - Zoom / pan (d3-zoom, preserves state across re-renders)
 *   - Drag to reposition nodes
 *   - Click  → select node (opens detail panel, highlights connected edges)
 *   - Double-click → 2-hop focus (fades everything outside the neighbourhood)
 *   - Hover  → dim unconnected edges, show event label
 *   - SVG click → clear selection
 *   - Search bar → center + select any entity
 *   - Arrowheads on directed "causes" edges
 *   - Glow filter on selected node
 *
 * Stores: graphStore (filteredNodes, filteredEdges, selectedNodeId, selectNode,
 *                     selectEdge, graphData)
 */

import {
  useEffect,
  useRef,
  useState,
  useMemo,
  useCallback,
} from 'react'
import * as d3 from 'd3'
import { useGraphStore } from '@/stores'
import type { GraphNode, GraphEdge } from '@/types/graph'
import { nodeColor, edgeStyle, GROUP_COLORS, type EdgeStyle } from './graphConstants'
import SearchBar from './SearchBar'

// ── Constants ─────────────────────────────────────────────────────────────────

const INITIAL_EVENT_LIMIT = 50
const EVENT_PAGE_SIZE     = 50

// ── Simulation types ──────────────────────────────────────────────────────────

interface SimNode extends d3.SimulationNodeDatum {
  id:         string
  label:      string
  group:      string
  type:       string
  properties: Record<string, unknown>
  radius:     number
  color:      string
}

interface SimLink extends d3.SimulationLinkDatum<SimNode> {
  id:    string
  type:  string
  style: EdgeStyle
  label: string
}

// ── Helpers ───────────────────────────────────────────────────────────────────

function computeRadius(node: GraphNode, edgesByNode: Map<string, GraphEdge[]>): number {
  if (node.group === 'Character') {
    const n = (edgesByNode.get(node.id) ?? []).filter(
      (e) => e.type === 'participatesIn' || e.type === 'hasParticipant',
    ).length
    return 6 + Math.min(n * 1.5, 14)
  }
  if (node.group === 'Event') {
    const imp = Number(node.properties?.importance_score ?? 0.5)
    return 4 + imp * 9
  }
  if (node.group === 'Location') return 7
  return 5
}

function shouldPersistLabel(node: SimNode): boolean {
  return node.group === 'Character'
}

function truncate(s: string, max: number) {
  return s.length > max ? s.slice(0, max - 1) + '…' : s
}

function getId(ref: string | number | SimNode): string {
  if (typeof ref === 'string') return ref
  if (typeof ref === 'number') return String(ref)
  return ref.id
}

// ── Main component ─────────────────────────────────────────────────────────────

export default function Graph2DCanvas() {
  // ── Refs (D3 state — never trigger React re-renders) ──────────────────────
  const containerRef       = useRef<HTMLDivElement>(null)
  const svgRef             = useRef<SVGSVGElement>(null)
  const simulationRef      = useRef<d3.Simulation<SimNode, SimLink> | null>(null)
  const zoomRef            = useRef<d3.ZoomBehavior<SVGSVGElement, unknown> | null>(null)
  const savedTransformRef  = useRef<d3.ZoomTransform>(d3.zoomIdentity)
  const savedPositionsRef  = useRef<Map<string, { x: number; y: number }>>(new Map())
  // Saved D3 selections — used by secondary effects
  const edgeSelRef         = useRef<d3.Selection<SVGLineElement, SimLink, SVGGElement, unknown> | null>(null)
  const nodeSelRef         = useRef<d3.Selection<SVGGElement, SimNode, SVGGElement, unknown> | null>(null)

  // ── React state ───────────────────────────────────────────────────────────
  const [dimensions, setDimensions] = useState({ width: 900, height: 600 })
  const [eventLimit, setEventLimit] = useState(INITIAL_EVENT_LIMIT)
  const [focusNodeId, setFocusNodeId] = useState<string | null>(null)

  // ── Store ─────────────────────────────────────────────────────────────────
  const filteredNodes  = useGraphStore((s) => s.filteredNodes)
  const filteredEdges  = useGraphStore((s) => s.filteredEdges)
  const selectedNodeId = useGraphStore((s) => s.selectedNodeId)

  // ── ResizeObserver ────────────────────────────────────────────────────────
  useEffect(() => {
    const el = containerRef.current
    if (!el) return
    const ro = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect
      if (width > 0 && height > 0) setDimensions({ width, height })
    })
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  // ── Progressive loading — derive displayed subset ─────────────────────────
  const { displayedNodes, displayedEdges, totalEvents } = useMemo(() => {
    const characters = filteredNodes.filter((n) => n.group === 'Character')

    const sortedEvents = filteredNodes
      .filter((n) => n.group === 'Event')
      .sort(
        (a, b) =>
          Number(b.properties?.importance_score ?? 0) -
          Number(a.properties?.importance_score ?? 0),
      )

    const visibleEvents = sortedEvents.slice(0, eventLimit)
    const others = filteredNodes.filter(
      (n) => n.group !== 'Character' && n.group !== 'Event',
    )

    const visibleSet = new Set([
      ...characters.map((n) => n.id),
      ...visibleEvents.map((n) => n.id),
      ...others.map((n) => n.id),
    ])

    return {
      displayedNodes: [...characters, ...visibleEvents, ...others],
      displayedEdges: filteredEdges.filter(
        (e) =>
          visibleSet.has(e.source as string) &&
          visibleSet.has(e.target as string),
      ),
      totalEvents: sortedEvents.length,
    }
  }, [filteredNodes, filteredEdges, eventLimit])

  // ── Main D3 effect — runs when displayed data or dimensions change ─────────
  useEffect(() => {
    const svgEl = containerRef.current
    if (!svgEl || displayedNodes.length === 0) return

    const { width, height } = dimensions

    // Save positions of currently simulated nodes before clearing
    simulationRef.current?.stop()
    simulationRef.current?.nodes().forEach((n) => {
      if (n.x != null && n.y != null) {
        savedPositionsRef.current.set(n.id, { x: n.x, y: n.y })
      }
    })

    // ── Build edge adjacency map for radius calculation ──
    const edgesByNode = new Map<string, GraphEdge[]>()
    for (const e of displayedEdges) {
      for (const id of [e.source as string, e.target as string]) {
        if (!edgesByNode.has(id)) edgesByNode.set(id, [])
        edgesByNode.get(id)!.push(e)
      }
    }

    // ── Build sim nodes (preserve positions where available) ──
    const simNodes: SimNode[] = displayedNodes.map((n) => {
      const saved = savedPositionsRef.current.get(n.id)
      return {
        id:         n.id,
        label:      n.label,
        group:      n.group,
        type:       n.type,
        properties: n.properties ?? {},
        radius:     computeRadius(n, edgesByNode),
        color:      nodeColor(n.type, n.group),
        x: saved?.x ?? width  / 2 + (Math.random() - 0.5) * 300,
        y: saved?.y ?? height / 2 + (Math.random() - 0.5) * 300,
      }
    })

    const nodeById = new Map(simNodes.map((n) => [n.id, n]))

    // ── Build sim links ──
    const simLinks: SimLink[] = displayedEdges
      .filter((e) => nodeById.has(e.source as string) && nodeById.has(e.target as string))
      .map((e) => ({
        id:     e.id,
        type:   e.type,
        style:  edgeStyle(e.type),
        label:  e.label,
        source: e.source as string,
        target: e.target as string,
      }))

    // ── SVG setup ──
    const svg = d3.select(svgRef.current!)
    svg.selectAll('*').remove()
    svg.attr('width', width).attr('height', height)

    // ── Defs — arrowheads + glow ──
    const defs = svg.append('defs')

    // Arrowhead for "causes" (directed causal chain)
    defs
      .append('marker')
      .attr('id', 'arrow-causes')
      .attr('markerWidth', 9).attr('markerHeight', 7)
      .attr('refX', 7).attr('refY', 3.5)
      .attr('orient', 'auto')
      .append('polygon')
      .attr('points', '0 0, 9 3.5, 0 7')
      .attr('fill', '#f97316')
      .attr('opacity', 0.85)

    // Glow filter for selected node
    const glow = defs
      .append('filter')
      .attr('id', 'sel-glow')
      .attr('x', '-60%').attr('y', '-60%')
      .attr('width', '220%').attr('height', '220%')
    glow.append('feGaussianBlur').attr('stdDeviation', 3.5).attr('result', 'blur')
    const fm = glow.append('feMerge')
    fm.append('feMergeNode').attr('in', 'blur')
    fm.append('feMergeNode').attr('in', 'SourceGraphic')

    // ── Zoom container ──
    const zoomG = svg.append('g').attr('class', 'zoom-layer')

    // ── Edges layer ──
    const edgesG = zoomG.append('g').attr('class', 'edges-layer')
    const edgeSel = edgesG
      .selectAll<SVGLineElement, SimLink>('line')
      .data(simLinks, (d) => d.id)
      .enter()
      .append('line')
      .attr('class', 'edge')
      .attr('data-id', (d) => d.id)
      .attr('stroke',           (d) => d.style.stroke)
      .attr('stroke-width',     (d) => d.style.strokeWidth)
      .attr('stroke-dasharray', (d) => d.style.strokeDasharray ?? '')
      .attr('opacity',          (d) => d.style.baseOpacity)
      .attr('marker-end',       (d) => d.style.arrowId ? `url(#${d.style.arrowId})` : '')
      .style('cursor', 'pointer')
      .on('click', (event, d) => {
        event.stopPropagation()
        useGraphStore.getState().selectEdge(d.id)
      })

    edgeSelRef.current = edgeSel

    // ── Nodes layer ──
    const nodesG = zoomG.append('g').attr('class', 'nodes-layer')
    const nodeSel = nodesG
      .selectAll<SVGGElement, SimNode>('g.node')
      .data(simNodes, (d) => d.id)
      .enter()
      .append('g')
      .attr('class', 'node')
      .attr('data-id', (d) => d.id)
      .style('cursor', 'pointer')

    nodeSelRef.current = nodeSel

    // Circle
    nodeSel
      .append('circle')
      .attr('r',            (d) => d.radius)
      .attr('fill',         (d) => d.color)
      .attr('fill-opacity', 0.88)
      .attr('stroke',       (d) => d3.color(d.color)?.darker(0.6)?.formatHex() ?? d.color)
      .attr('stroke-width', 1.5)

    // Persistent labels for Character nodes
    nodeSel
      .filter((d) => shouldPersistLabel(d))
      .append('text')
      .attr('class', 'char-label')
      .attr('text-anchor', 'middle')
      .attr('dy', (d) => d.radius + 11)
      .attr('font-size', '10px')
      .attr('font-weight', '500')
      .attr('fill', '#c9d1d9')
      .attr('paint-order', 'stroke')
      .attr('stroke', 'rgba(13,17,23,0.9)')
      .attr('stroke-width', 3)
      .attr('pointer-events', 'none')
      .text((d) => d.label)

    // Event labels — visible only on hover
    nodeSel
      .filter((d) => d.group === 'Event')
      .append('text')
      .attr('class', 'event-label')
      .attr('text-anchor', 'middle')
      .attr('dy', (d) => -(d.radius + 5))
      .attr('font-size', '8.5px')
      .attr('fill', '#8b949e')
      .attr('paint-order', 'stroke')
      .attr('stroke', 'rgba(13,17,23,0.9)')
      .attr('stroke-width', 2.5)
      .attr('pointer-events', 'none')
      .style('display', 'none')
      .text((d) => truncate(d.label, 30))

    // ── Interaction: click ──
    nodeSel.on('click', (event, d) => {
      event.stopPropagation()
      const store = useGraphStore.getState()
      store.selectedNodeId === d.id ? store.selectNode(null) : store.selectNode(d.id)
    })

    // ── Interaction: double-click → 2-hop focus ──
    nodeSel.on('dblclick', (event, d) => {
      event.stopPropagation()
      setFocusNodeId((prev) => (prev === d.id ? null : d.id))
    })

    // ── Interaction: hover ──
    nodeSel
      .on('mouseenter', (event, d) => {
        d3.select(event.currentTarget as Element)
          .select('.event-label')
          .style('display', null)

        edgeSel
          .attr('opacity', (e) => {
            const s = getId(e.source), t = getId(e.target)
            return s === d.id || t === d.id ? 1 : 0.08
          })
          .attr('stroke-width', (e) => {
            const s = getId(e.source), t = getId(e.target)
            return s === d.id || t === d.id
              ? e.style.strokeWidth + 0.75
              : e.style.strokeWidth
          })
      })
      .on('mouseleave', (event) => {
        d3.select(event.currentTarget as Element)
          .select('.event-label')
          .style('display', 'none')

        // Restore edge styles unless a node is still selected
        const sel = useGraphStore.getState().selectedNodeId
        if (sel) {
          edgeSel
            .attr('opacity', (e) => {
              const s = getId(e.source), t = getId(e.target)
              return s === sel || t === sel ? 1 : 0.08
            })
            .attr('stroke-width', (e) => e.style.strokeWidth)
        } else {
          edgeSel
            .attr('opacity', (e) => e.style.baseOpacity)
            .attr('stroke-width', (e) => e.style.strokeWidth)
        }
      })

    // Click on SVG background → clear selection
    svg.on('click', () => {
      useGraphStore.getState().selectNode(null)
      useGraphStore.getState().selectEdge(null)
    })

    // ── Drag ──
    const drag = d3
      .drag<SVGGElement, SimNode>()
      .on('start', (event, d) => {
        if (!event.active) simulation.alphaTarget(0.3).restart()
        d.fx = d.x
        d.fy = d.y
      })
      .on('drag', (event, d) => {
        d.fx = event.x
        d.fy = event.y
      })
      .on('end', (event, d) => {
        if (!event.active) simulation.alphaTarget(0)
        d.fx = null
        d.fy = null
      })

    nodeSel.call(drag as Parameters<typeof nodeSel.call>[0])

    // ── Zoom & Pan ──
    const zoom = d3
      .zoom<SVGSVGElement, unknown>()
      .scaleExtent([0.04, 8])
      .on('zoom', (event: d3.D3ZoomEvent<SVGSVGElement, unknown>) => {
        zoomG.attr('transform', event.transform.toString())
        savedTransformRef.current = event.transform
      })

    svg.call(zoom)
    // Restore previous zoom state
    svg.call(zoom.transform, savedTransformRef.current)
    zoomRef.current = zoom

    // ── Force simulation ──
    const simulation = d3
      .forceSimulation<SimNode, SimLink>(simNodes)
      .force(
        'link',
        d3
          .forceLink<SimNode, SimLink>(simLinks)
          .id((d) => d.id)
          .distance((d) => {
            if (d.type === 'causes' || d.type === 'precedes') return 90
            if (d.type === 'participatesIn' || d.type === 'hasParticipant') return 110
            if (d.type === 'occursAt' || d.type === 'hasLocation') return 70
            return 80
          })
          .strength(0.35),
      )
      .force(
        'charge',
        d3
          .forceManyBody<SimNode>()
          .strength((d) => -(90 + d.radius * 9))
          .distanceMax(350),
      )
      .force(
        'collide',
        d3
          .forceCollide<SimNode>()
          .radius((d) => d.radius + 6)
          .strength(0.85),
      )
      .force('center', d3.forceCenter(width / 2, height / 2).strength(0.04))
      // Gentle attractor toward centre keeps disconnected nodes from drifting
      .force('x', d3.forceX<SimNode>(width  / 2).strength(0.02))
      .force('y', d3.forceY<SimNode>(height / 2).strength(0.02))
      .alphaDecay(0.025)     // settle in ~3 s rather than the default ~7 s
      .velocityDecay(0.38)

    simulationRef.current = simulation

    // ── Tick handler (D3 → SVG, no React) ──
    simulation.on('tick', () => {
      edgeSel
        .attr('x1', (d) => (d.source as SimNode).x ?? 0)
        .attr('y1', (d) => (d.source as SimNode).y ?? 0)
        .attr('x2', (d) => {
          const src = d.source as SimNode
          const tgt = d.target as SimNode
          if (!d.style.arrowId) return tgt.x ?? 0
          const dx = (tgt.x ?? 0) - (src.x ?? 0)
          const dy = (tgt.y ?? 0) - (src.y ?? 0)
          const dist = Math.hypot(dx, dy) || 1
          return (tgt.x ?? 0) - (dx / dist) * (tgt.radius + 9)
        })
        .attr('y2', (d) => {
          const src = d.source as SimNode
          const tgt = d.target as SimNode
          if (!d.style.arrowId) return tgt.y ?? 0
          const dx = (tgt.x ?? 0) - (src.x ?? 0)
          const dy = (tgt.y ?? 0) - (src.y ?? 0)
          const dist = Math.hypot(dx, dy) || 1
          return (tgt.y ?? 0) - (dy / dist) * (tgt.radius + 9)
        })

      nodeSel.attr('transform', (d) => `translate(${d.x ?? 0},${d.y ?? 0})`)
    })

    return () => {
      simulation.stop()
      svg.on('.zoom', null)
      svg.on('click', null)
    }
  }, [displayedNodes, displayedEdges, dimensions])

  // ── Selection effect (runs when selectedNodeId changes) ───────────────────
  useEffect(() => {
    const sel = edgeSelRef.current
    const nds = nodeSelRef.current
    if (!sel || !nds) return

    // Update circle border + glow on all nodes
    nds.each(function (d) {
      const isSelected = d.id === selectedNodeId
      d3.select(this)
        .select('circle')
        .attr('stroke-width', isSelected ? 3 : 1.5)
        .attr('stroke',
          isSelected
            ? '#79c0ff'
            : d3.color(d.color)?.darker(0.6)?.formatHex() ?? d.color,
        )
        .attr('filter', isSelected ? 'url(#sel-glow)' : null)
    })

    if (!selectedNodeId) {
      sel
        .attr('opacity', (d) => d.style.baseOpacity)
        .attr('stroke-width', (d) => d.style.strokeWidth)
      return
    }

    // Highlight edges connected to selected node; dim others
    sel
      .attr('opacity', (d) => {
        const s = getId(d.source), t = getId(d.target)
        return s === selectedNodeId || t === selectedNodeId ? 1 : 0.08
      })
      .attr('stroke-width', (d) => {
        const s = getId(d.source), t = getId(d.target)
        return s === selectedNodeId || t === selectedNodeId
          ? d.style.strokeWidth + 0.5
          : d.style.strokeWidth
      })
  }, [selectedNodeId])

  // ── Focus effect — 2-hop neighbourhood ───────────────────────────────────
  useEffect(() => {
    const sel = edgeSelRef.current
    const nds = nodeSelRef.current
    if (!sel || !nds) return

    if (!focusNodeId) {
      nds.style('opacity', null)
      sel.style('opacity', null)
      return
    }

    // Hop 1: directly connected nodes
    const hop1 = new Set<string>([focusNodeId])
    sel.each((d) => {
      const s = getId(d.source), t = getId(d.target)
      if (s === focusNodeId) hop1.add(t)
      if (t === focusNodeId) hop1.add(s)
    })

    // Hop 2: nodes connected to hop-1
    const hop2 = new Set<string>()
    sel.each((d) => {
      const s = getId(d.source), t = getId(d.target)
      if (hop1.has(s) && !hop1.has(t)) hop2.add(t)
      if (hop1.has(t) && !hop1.has(s)) hop2.add(s)
    })

    const visible = new Set([...hop1, ...hop2])

    nds.style('opacity', (d) => (visible.has(d.id) ? null : '0.06'))
    sel.style('opacity', (d) => {
      const s = getId(d.source), t = getId(d.target)
      return visible.has(s) && visible.has(t) ? null : '0.03'
    })
  }, [focusNodeId])

  // ── Zoom-to-node (called from SearchBar) ──────────────────────────────────
  const zoomToNode = useCallback(
    (nodeId: string) => {
      const svgEl = svgRef.current
      if (!svgEl || !zoomRef.current) return

      const node = simulationRef.current?.nodes().find((n) => n.id === nodeId)
      if (!node || node.x == null || node.y == null) return

      const { width, height } = dimensions
      const scale = 2.2
      const tx = width  / 2 - node.x * scale
      const ty = height / 2 - node.y * scale

      d3.select(svgEl)
        .transition()
        .duration(650)
        .ease(d3.easeCubicInOut)
        .call(
          zoomRef.current.transform,
          d3.zoomIdentity.translate(tx, ty).scale(scale),
        )

      useGraphStore.getState().selectNode(nodeId)
    },
    [dimensions],
  )

  // ── Zoom-to-fit ───────────────────────────────────────────────────────────
  const zoomToFit = useCallback(() => {
    const svgEl = svgRef.current
    if (!svgEl || !zoomRef.current || !simulationRef.current) return
    const nodes = simulationRef.current.nodes()
    if (nodes.length === 0) return

    const xs = nodes.map((n) => n.x ?? 0)
    const ys = nodes.map((n) => n.y ?? 0)
    const x0 = Math.min(...xs), x1 = Math.max(...xs)
    const y0 = Math.min(...ys), y1 = Math.max(...ys)
    const { width, height } = dimensions
    const pad = 60
    const scale = Math.min(
      (width  - pad * 2) / (x1 - x0 || 1),
      (height - pad * 2) / (y1 - y0 || 1),
      4,
    )
    const tx = width  / 2 - ((x0 + x1) / 2) * scale
    const ty = height / 2 - ((y0 + y1) / 2) * scale

    d3.select(svgEl)
      .transition()
      .duration(700)
      .ease(d3.easeCubicInOut)
      .call(
        zoomRef.current.transform,
        d3.zoomIdentity.translate(tx, ty).scale(scale),
      )
  }, [dimensions])

  // ── Derived: all filteredNodes for search (not just displayed) ────────────
  const allNodes = filteredNodes

  const hasMore = totalEvents > eventLimit
  const shownEvents = Math.min(eventLimit, totalEvents)

  // ── Render ────────────────────────────────────────────────────────────────
  return (
    <div
      ref={containerRef}
      style={{ position: 'relative', width: '100%', height: '100%', overflow: 'hidden' }}
    >
      {/* SVG canvas */}
      <svg
        ref={svgRef}
        style={{ display: 'block', width: '100%', height: '100%' }}
      />

      {/* ── Toolbar overlay ── */}
      <div
        style={{
          position: 'absolute',
          top: '0.75rem',
          left: '0.75rem',
          right: '0.75rem',
          display: 'flex',
          alignItems: 'flex-start',
          justifyContent: 'space-between',
          pointerEvents: 'none',
          gap: '0.75rem',
        }}
      >
        {/* Left: Search */}
        <div style={{ pointerEvents: 'all' }}>
          <SearchBar nodes={allNodes} onSelect={zoomToNode} />
        </div>

        {/* Right: Controls */}
        <div
          style={{
            display: 'flex',
            gap: '0.375rem',
            pointerEvents: 'all',
          }}
        >
          {/* Zoom-to-fit */}
          <ToolButton title="Zoom to fit" onClick={zoomToFit}>⊞</ToolButton>

          {/* Focus badge */}
          {focusNodeId && (
            <ToolButton
              title="Exit 2-hop focus"
              onClick={() => setFocusNodeId(null)}
              accent
            >
              Focus ✕
            </ToolButton>
          )}
        </div>
      </div>

      {/* ── Progressive load footer ── */}
      {filteredNodes.length > 0 && (
        <div
          style={{
            position: 'absolute',
            bottom: '0.75rem',
            left: '50%',
            transform: 'translateX(-50%)',
            display: 'flex',
            alignItems: 'center',
            gap: '0.75rem',
            padding: '0.375rem 0.875rem',
            background: 'rgba(9,8,6,0.88)',
            backdropFilter: 'blur(6px)',
            border: '1px solid var(--color-border)',
            borderRadius: '999px',
            fontSize: '0.75rem',
            color: 'var(--color-text-muted)',
            fontFamily: 'var(--font-mono)',
          }}
        >
          <span>
            {displayedNodes.length} nodes · {displayedEdges.length} edges
            {totalEvents > 0 &&
              ` · events ${shownEvents}/${totalEvents}`}
          </span>

          {hasMore && (
            <button
              type="button"
              onClick={() => setEventLimit((l) => l + EVENT_PAGE_SIZE)}
              style={{
                padding: '0.1875rem 0.625rem',
                background: 'var(--color-accent-muted)',
                border: '1px solid var(--color-accent)',
                borderRadius: '999px',
                color: 'var(--color-accent)',
                fontSize: '0.6875rem',
                fontWeight: 600,
                cursor: 'pointer',
                letterSpacing: '0.02em',
              }}
            >
              + {Math.min(EVENT_PAGE_SIZE, totalEvents - eventLimit)} more events
            </button>
          )}
        </div>
      )}

      {/* ── Empty state ── */}
      {filteredNodes.length === 0 && (
        <div
          style={{
            position: 'absolute',
            inset: 0,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            color: 'var(--color-text-muted)',
            fontSize: '0.875rem',
            pointerEvents: 'none',
          }}
        >
          No nodes match the current filters.
        </div>
      )}

      {/* ── Legend ── */}
      <GraphLegend />
    </div>
  )
}

// ── Tiny toolbar button ───────────────────────────────────────────────────────

function ToolButton({
  children,
  onClick,
  title,
  accent,
}: {
  children: React.ReactNode
  onClick: () => void
  title?: string
  accent?: boolean
}) {
  return (
    <button
      type="button"
      title={title}
      onClick={onClick}
      style={{
        padding: '0.375rem 0.625rem',
        background: accent ? 'var(--color-accent-muted)' : 'rgba(9,8,6,0.92)',
        backdropFilter: 'blur(6px)',
        border: `1px solid ${accent ? 'var(--color-accent)' : 'var(--color-border)'}`,
        borderRadius: '0.375rem',
        color: accent ? 'var(--color-accent)' : 'var(--color-text-secondary)',
        fontSize: '0.8125rem',
        cursor: 'pointer',
        lineHeight: 1,
      }}
    >
      {children}
    </button>
  )
}

// ── Colour legend ─────────────────────────────────────────────────────────────

function GraphLegend() {
  const items = Object.entries(GROUP_COLORS)
  return (
    <div
      style={{
        position: 'absolute',
        bottom: '0.75rem',
        right: '0.75rem',
        display: 'flex',
        flexDirection: 'column',
        gap: '0.3125rem',
        padding: '0.625rem 0.75rem',
        background: 'rgba(9,8,6,0.88)',
        backdropFilter: 'blur(6px)',
        border: '1px solid var(--color-border)',
        borderRadius: '0.5rem',
      }}
    >
      {items.map(([group, color]) => (
        <div key={group} style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
          <span
            style={{
              width: '8px',
              height: '8px',
              borderRadius: '50%',
              background: color,
              flexShrink: 0,
            }}
          />
          <span style={{ fontSize: '0.6875rem', color: 'var(--color-text-muted)' }}>
            {group}
          </span>
        </div>
      ))}
    </div>
  )
}
