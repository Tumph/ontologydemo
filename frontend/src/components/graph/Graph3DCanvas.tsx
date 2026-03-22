/**
 * Graph3DCanvas — react-force-graph-3d (Three.js) visualization.
 *
 * Architecture:
 *   The library drives the WebGL render loop and Three.js scene. React manages
 *   progressive-load state and overlaid HTML UI. Imperative handles on `fgRef`
 *   control camera and force configuration.
 *
 * Key 3D-specific features:
 *   Z-axis = story time (events pinned at their storyTimeOrder Z; characters and
 *   locations float to the weighted average Z of their connected events via a
 *   custom soft-Z force).  Top of space = beginning of story.
 *
 *   Geometry by type:
 *     Character  → Sphere    (warm tones)
 *     Event      → Octahedron (cool tones)
 *     Location   → Box       (earthy tones)
 *     Other      → Sphere (smaller)
 *
 *   "causes" edges carry animated directional particles — watch causation
 *   cascade through the narrative.
 *
 *   Selection glow  : emissive highlight via stored material references.
 *   Camera fly-to   : double-click or search to smoothly orbit to a node.
 *   LOD labels      : character name sprites always visible; event/location labels
 *                     appear only on hover (HTML tooltip).
 *
 * Stores: graphStore (filteredNodes, filteredEdges, selectedNodeId, selectNode,
 *                     selectEdge)
 */

import {
  useRef,
  useState,
  useMemo,
  useEffect,
  useCallback,
} from 'react'
import ForceGraph3D from 'react-force-graph-3d'
import * as THREE from 'three'
import { useGraphStore } from '@/stores'
import type { GraphEdge } from '@/types/graph'
import { nodeColor, GROUP_COLORS, EDGE_STYLES } from './graphConstants'
import SearchBar from './SearchBar'

// ── Constants ─────────────────────────────────────────────────────────────────

const INITIAL_EVENT_LIMIT = 50
const EVENT_PAGE_SIZE     = 50
const Z_TOP               =  320   // beginning of story (high Z)
const Z_BOTTOM            = -320   // end of story (low Z)
const Z_RANGE             = Z_TOP - Z_BOTTOM

// ── Internal node / link shapes ───────────────────────────────────────────────

/** Everything the library needs plus our domain fields. */
interface Node3D {
  // Domain
  id:         string
  label:      string
  group:      string
  type:       string
  properties: Record<string, unknown>
  radius:     number
  color:      string
  // Physics
  fz?:        number   // hard-fixed Z for events
  targetZ?:   number   // soft-target Z for chars/locations
  // Populated by simulation at runtime
  x?:         number
  y?:         number
  z?:         number
}

interface Link3D {
  source:          string
  target:          string
  id:              string
  type:            string
  color:           string
  width:           number
  particles:       number
  particleColor:   string
  particleSpeed:   number
  particleWidth:   number
}

// ── Minimal ref type for the ForceGraph3D instance ────────────────────────────

interface FGInstance {
  cameraPosition(
    position?: Partial<{ x: number; y: number; z: number }>,
    lookAt?:   { x: number; y: number; z: number },
    ms?:       number,
  ): void
  scene():    THREE.Scene
  camera():   THREE.Camera
  renderer(): THREE.WebGLRenderer
  d3Force(name: string, force?: unknown): unknown
  zoomToFit(duration?: number, padding?: number): void
  pauseAnimation(): void
  resumeAnimation(): void
}

// ── Geometry factories ────────────────────────────────────────────────────────

function makeGeometry(group: string, r: number): THREE.BufferGeometry {
  switch (group) {
    case 'Character':  return new THREE.SphereGeometry(r, 14, 10)
    case 'Event':      return new THREE.OctahedronGeometry(r, 0)
    case 'Location':   return new THREE.BoxGeometry(r * 1.7, r * 1.7, r * 1.7)
    default:           return new THREE.SphereGeometry(r * 0.85, 10, 7)
  }
}

// ── Canvas-texture label sprite for Character nodes ───────────────────────────

function makeCharLabelSprite(text: string, hexColor: string): THREE.Sprite {
  const fontSize = 13
  // Measure
  const canvas = document.createElement('canvas')
  const ctx    = canvas.getContext('2d')!
  ctx.font = `600 ${fontSize}px Inter, system-ui, sans-serif`
  const tw  = ctx.measureText(text).width
  const pad = 10
  canvas.width  = Math.ceil(tw) + pad * 2
  canvas.height = fontSize + pad

  // Re-apply font after resize
  ctx.font            = `600 ${fontSize}px Inter, system-ui, sans-serif`
  ctx.textBaseline    = 'middle'

  // Background pill
  ctx.fillStyle = 'rgba(13,17,23,0.78)'
  roundRect(ctx, 0, 0, canvas.width, canvas.height, 4)
  ctx.fill()

  // Text shadow
  ctx.strokeStyle = 'rgba(0,0,0,0.7)'
  ctx.lineWidth   = 3
  ctx.strokeText(text, pad, canvas.height / 2)

  // Text
  ctx.fillStyle = hexColor
  ctx.fillText(text, pad, canvas.height / 2)

  const texture  = new THREE.CanvasTexture(canvas)
  texture.needsUpdate = true
  const mat    = new THREE.SpriteMaterial({ map: texture, depthWrite: false })
  const sprite = new THREE.Sprite(mat)
  const scale  = canvas.width / canvas.height
  sprite.scale.set(scale * 7, 7, 1)
  return sprite
}

function roundRect(
  ctx: CanvasRenderingContext2D,
  x: number, y: number, w: number, h: number, r: number,
) {
  ctx.beginPath()
  ctx.moveTo(x + r, y)
  ctx.lineTo(x + w - r, y)
  ctx.quadraticCurveTo(x + w, y, x + w, y + r)
  ctx.lineTo(x + w, y + h - r)
  ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h)
  ctx.lineTo(x + r, y + h)
  ctx.quadraticCurveTo(x, y + h, x, y + h - r)
  ctx.lineTo(x, y + r)
  ctx.quadraticCurveTo(x, y, x + r, y)
  ctx.closePath()
}

// ── Main component ─────────────────────────────────────────────────────────────

export default function Graph3DCanvas() {
  // ── Refs ──────────────────────────────────────────────────────────────────
  const fgRef           = useRef<FGInstance | null>(null)
  const containerRef    = useRef<HTMLDivElement>(null)
  const materialsRef    = useRef(new Map<string, THREE.MeshPhongMaterial>())
  const graphNodesRef   = useRef<Node3D[]>([])
  const lightsAddedRef  = useRef(false)
  const forcesSetRef    = useRef(false)
  const lastClickRef    = useRef<{ id: string; time: number } | null>(null)

  // ── State ─────────────────────────────────────────────────────────────────
  const [dimensions,  setDimensions]  = useState({ width: 900, height: 600 })
  const [eventLimit,  setEventLimit]  = useState(INITIAL_EVENT_LIMIT)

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

  // ── Progressive loading ───────────────────────────────────────────────────
  const { displayedNodes, displayedEdges, totalEvents } = useMemo(() => {
    const characters = filteredNodes.filter((n) => n.group === 'Character')

    const sortedEvents = [...filteredNodes.filter((n) => n.group === 'Event')].sort(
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

  // ── Pre-process graph data: Z positions + node geometry params ────────────
  const { graphNodes, graphLinks } = useMemo(() => {
    // ── Compute Z positions for events ──
    const eventNodes = displayedNodes.filter((n) => n.group === 'Event')

    const rawTimes = eventNodes.map((n) => {
      const order   = Number(n.properties?.story_time_order ?? 0)
      const chapter = Number(n.properties?.chapter ?? 0)
      return order > 0 ? order : chapter
    })

    const validTimes = rawTimes.filter((t) => t > 0)
    const minT = validTimes.length > 0 ? Math.min(...validTimes) : 0
    const maxT = validTimes.length > 0 ? Math.max(...validTimes) : 1

    const timeToZ = (t: number) => {
      const norm = (t - minT) / (maxT - minT || 1) // 0 = earliest, 1 = latest
      return Z_TOP - norm * Z_RANGE                  // high Z = early, low Z = late
    }

    // Map eventId → fixed Z
    const eventZMap = new Map<string, number>()
    eventNodes.forEach((n, i) => {
      const t = rawTimes[i]
      eventZMap.set(n.id, t > 0 ? timeToZ(t) : 0)
    })

    // ── Adjacency for character/location Z averaging ──
    const adjMap = new Map<string, string[]>()
    for (const e of displayedEdges) {
      const s = e.source as string
      const t = e.target as string
      ;(adjMap.get(s) ?? (adjMap.set(s, []), adjMap.get(s)!)).push(t)
      ;(adjMap.get(t) ?? (adjMap.set(t, []), adjMap.get(t)!)).push(s)
    }

    // For non-event nodes, compute average Z of directly connected events
    const nonEventTargetZ = new Map<string, number>()
    for (const n of displayedNodes) {
      if (n.group === 'Event') continue
      const neighbourZs = (adjMap.get(n.id) ?? [])
        .map((id) => eventZMap.get(id))
        .filter((z): z is number => z !== undefined)
      if (neighbourZs.length > 0) {
        nonEventTargetZ.set(
          n.id,
          neighbourZs.reduce((a, b) => a + b, 0) / neighbourZs.length,
        )
      }
    }

    // ── Build edge adjacency for character radius ──
    const edgesByNode = new Map<string, GraphEdge[]>()
    for (const e of displayedEdges) {
      for (const id of [e.source as string, e.target as string]) {
        if (!edgesByNode.has(id)) edgesByNode.set(id, [])
        edgesByNode.get(id)!.push(e)
      }
    }

    // ── Build Node3D objects ──
    const gNodes: Node3D[] = displayedNodes.map((n) => {
      let radius = 5
      if (n.group === 'Character') {
        const participations = (edgesByNode.get(n.id) ?? []).filter(
          (e) => e.type === 'participatesIn' || e.type === 'hasParticipant',
        ).length
        radius = 5 + Math.min(participations * 1.2, 11)
      } else if (n.group === 'Event') {
        const imp = Number(n.properties?.importance_score ?? 0.5)
        radius = 3.5 + imp * 7.5
      } else if (n.group === 'Location') {
        radius = 6
      }

      const isEvent = n.group === 'Event'

      return {
        id:         n.id,
        label:      n.label,
        group:      n.group,
        type:       n.type,
        properties: n.properties ?? {},
        radius,
        color: nodeColor(n.type, n.group),
        fz:      isEvent          ? eventZMap.get(n.id)      : undefined,
        targetZ: !isEvent         ? nonEventTargetZ.get(n.id): undefined,
      }
    })

    // ── Build Link3D objects ──
    const nodeIds = new Set(gNodes.map((n) => n.id))
    const gLinks: Link3D[] = displayedEdges
      .filter(
        (e) =>
          nodeIds.has(e.source as string) && nodeIds.has(e.target as string),
      )
      .map((e) => {
        const style  = EDGE_STYLES[e.type] ?? EDGE_STYLES.default
        const causal = e.type === 'causes'
        return {
          source:        e.source as string,
          target:        e.target as string,
          id:            e.id,
          type:          e.type,
          color:         style.stroke,
          width:         style.strokeWidth * 0.7,
          particles:     causal ? 4 : 0,
          particleColor: causal ? '#f97316' : style.stroke,
          particleSpeed: causal ? 0.0035 : 0,
          particleWidth: causal ? 2.5 : 1,
        }
      })

    return { graphNodes: gNodes, graphLinks: gLinks }
  }, [displayedNodes, displayedEdges])

  // Keep a ref in sync so the Z-force closure is always current
  graphNodesRef.current = graphNodes

  // Clear materials map when node set changes (nodeThreeObject will re-populate)
  useEffect(() => {
    materialsRef.current.clear()
    forcesSetRef.current = false   // re-configure forces for new topology
  }, [graphNodes])

  // ── Custom Three.js node object ───────────────────────────────────────────
  const nodeThreeObject = useCallback((nodeRaw: unknown) => {
    const n = nodeRaw as Node3D
    const threeColor = new THREE.Color(n.color)

    const geometry = makeGeometry(n.group, n.radius)
    const material = new THREE.MeshPhongMaterial({
      color:             threeColor,
      emissive:          new THREE.Color(0x000000),
      emissiveIntensity: 0,
      shininess:         90,
      transparent:       true,
      opacity:           0.9,
    })

    materialsRef.current.set(n.id, material)

    const mesh = new THREE.Mesh(geometry, material)

    if (n.group === 'Character') {
      // Add persistent label sprite above the sphere
      const sprite = makeCharLabelSprite(n.label, n.color)
      sprite.position.set(0, n.radius + 7, 0)
      const group = new THREE.Group()
      group.add(mesh)
      group.add(sprite)
      return group
    }

    return mesh
  }, []) // stable — reads only from node argument + refs

  // ── Selection: update material emissive on selectedNodeId change ──────────
  useEffect(() => {
    materialsRef.current.forEach((mat, nodeId) => {
      const selected = nodeId === selectedNodeId
      mat.emissive.set(selected ? 0x79c0ff : 0x000000)
      mat.emissiveIntensity = selected ? 0.55 : 0
    })
  }, [selectedNodeId])

  // ── One-time engine setup: lighting + force configuration ─────────────────
  const setupEngine = useCallback(() => {
    const fg = fgRef.current
    if (!fg) return

    // ── Lighting (add only once) ──
    if (!lightsAddedRef.current) {
      lightsAddedRef.current = true
      const scene = fg.scene()
      scene.add(new THREE.AmbientLight(0xffffff, 0.55))
      const dir = new THREE.DirectionalLight(0xffffff, 1.1)
      dir.position.set(150, 300, 150)
      scene.add(dir)
      const fill = new THREE.DirectionalLight(0x8899cc, 0.4)
      fill.position.set(-150, -200, -80)
      scene.add(fill)
      // Rim light from behind
      const rim = new THREE.DirectionalLight(0x334466, 0.35)
      rim.position.set(0, -300, -200)
      scene.add(rim)
    }

    // ── Force configuration (once per topology) ──
    if (!forcesSetRef.current) {
      forcesSetRef.current = true

      // Tune default forces
      const chargeForce = fg.d3Force('charge') as { strength: (n: (d: unknown) => number) => void } | undefined
      chargeForce?.strength((d: unknown) => {
        const n = d as Node3D
        // Strong repulsion for large nodes, gentler for small ones
        return -(60 + (n.radius ?? 5) * 12)
      })

      type LinkForceFn = {
        distance: (d: (l: unknown) => number) => LinkForceFn
        strength: (n: number) => LinkForceFn
      }
      const linkForce = fg.d3Force('link') as LinkForceFn | undefined
      if (linkForce) {
        linkForce
          .distance((l: unknown) => {
            const lk = l as Link3D
            if (lk.type === 'causes' || lk.type === 'precedes') return 100
            if (lk.type === 'participatesIn' || lk.type === 'hasParticipant') return 120
            if (lk.type === 'occursAt' || lk.type === 'hasLocation') return 80
            return 90
          })
          .strength(0.25)
      }

      // Remove the default centering force so Z layout isn't disturbed
      fg.d3Force('center', null)

      // Add soft-Z force: pull chars/locations toward their temporal average
      fg.d3Force('z-temporal', () => {
        for (const node of graphNodesRef.current) {
          if (node.targetZ === undefined) continue
          const n = node as Node3D & { z?: number; vz?: number }
          if (n.z === undefined) continue
          const delta = node.targetZ - n.z
          n.vz = ((n.vz ?? 0) + delta * 0.045) * 0.72
        }
      })
    }
  }, [])

  // ── Click → select; double-click → fly camera ────────────────────────────
  const handleNodeClick = useCallback((nodeRaw: unknown) => {
    const n     = nodeRaw as Node3D & { x?: number; y?: number; z?: number }
    const store = useGraphStore.getState()
    store.selectedNodeId === n.id ? store.selectNode(null) : store.selectNode(n.id)

    // Detect double-click (two clicks on same node within 300ms)
    const now = Date.now()
    if (lastClickRef.current?.id === n.id && now - lastClickRef.current.time < 300) {
      lastClickRef.current = null
      const fg = fgRef.current
      if (!fg) return
      const cx = n.x ?? 0, cy = n.y ?? 0, cz = n.z ?? 0
      const dist = n.radius * 10 + 90
      fg.cameraPosition(
        { x: cx, y: cy + dist * 0.15, z: cz + dist },
        { x: cx, y: cy, z: cz },
        1100,
      )
    } else {
      lastClickRef.current = { id: n.id, time: now }
    }
  }, [])

  // ── Background click → clear selection ───────────────────────────────────
  const handleBgClick = useCallback(() => {
    useGraphStore.getState().selectNode(null)
    useGraphStore.getState().selectEdge(null)
  }, [])

  // ── Reset camera ──────────────────────────────────────────────────────────
  const resetCamera = useCallback(() => {
    fgRef.current?.cameraPosition({ x: 0, y: 0, z: 750 }, { x: 0, y: 0, z: 0 }, 900)
  }, [])

  // ── Zoom to node (search bar) ─────────────────────────────────────────────
  const zoomToNode = useCallback(
    (nodeId: string) => {
      const fg = fgRef.current
      if (!fg) return
      const node = graphNodes.find((n) => n.id === nodeId) as
        | (Node3D & { x?: number; y?: number; z?: number })
        | undefined
      if (!node) return
      const cx = node.x ?? 0, cy = node.y ?? 0, cz = node.z ?? 0
      const dist = (node.radius ?? 8) * 10 + 90
      fg.cameraPosition(
        { x: cx, y: cy + dist * 0.15, z: cz + dist },
        { x: cx, y: cy, z: cz },
        800,
      )
      useGraphStore.getState().selectNode(nodeId)
    },
    [graphNodes],
  )

  // ── Hover HTML tooltip ────────────────────────────────────────────────────
  const nodeLabel = useCallback((nodeRaw: unknown): string => {
    const n   = nodeRaw as Node3D
    const imp = n.properties?.importance_score
    const ch  = n.properties?.chapter
    const to  = n.properties?.story_time_order
    const dot = `<span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${n.color};margin-right:5px;vertical-align:middle"></span>`
    const lines = [
      `${dot}<strong style="color:${n.color};font-size:13px">${n.label}</strong>`,
      `<span style="color:#6e7681;font-size:11px">${n.type}</span>`,
    ]
    if (ch  !== undefined) lines.push(`<span style="color:#484f58;font-size:11px">Chapter ${ch}</span>`)
    if (to  !== undefined) lines.push(`<span style="color:#484f58;font-size:11px">Story order: ${to}</span>`)
    if (imp !== undefined) lines.push(`<span style="color:#484f58;font-size:11px">Importance: ${Number(imp).toFixed(2)}</span>`)
    return `<div style="padding:8px 12px;line-height:1.65;font-family:Inter,system-ui,sans-serif;background:rgba(13,17,23,0.92);border:1px solid #30363d;border-radius:6px">${lines.join('<br>')}</div>`
  }, [])

  // ── Derived counters ──────────────────────────────────────────────────────
  const hasMore     = totalEvents > eventLimit
  const shownEvents = Math.min(eventLimit, totalEvents)

  // ── Render ────────────────────────────────────────────────────────────────
  return (
    <div
      ref={containerRef}
      style={{ position: 'relative', width: '100%', height: '100%', overflow: 'hidden' }}
    >
      {/* 3D canvas */}
      <ForceGraph3D
        ref={fgRef as React.MutableRefObject<any>}
        graphData={{ nodes: graphNodes as any[], links: graphLinks as any[] }}
        width={dimensions.width}
        height={dimensions.height}
        backgroundColor="#090806"
        showNavInfo={false}
        // Node rendering
        nodeId="id"
        nodeLabel={nodeLabel as (node: unknown) => string}
        nodeThreeObject={nodeThreeObject as (node: unknown) => THREE.Object3D}
        nodeThreeObjectExtend={false}
        // Link rendering
        linkColor={(l: unknown) => (l as Link3D).color}
        linkWidth={(l: unknown) => (l as Link3D).width}
        linkOpacity={0.55}
        linkDirectionalParticles={(l: unknown) => (l as Link3D).particles}
        linkDirectionalParticleColor={(l: unknown) => (l as Link3D).particleColor}
        linkDirectionalParticleSpeed={(l: unknown) => (l as Link3D).particleSpeed}
        linkDirectionalParticleWidth={(l: unknown) => (l as Link3D).particleWidth}
        // Interaction
        onNodeClick={handleNodeClick as (node: unknown, event: MouseEvent) => void}
        onBackgroundClick={handleBgClick}
        // Simulation tuning — run 80 warm ticks so it settles before user sees it
        warmupTicks={80}
        cooldownTime={5000}
        d3AlphaDecay={0.022}
        d3VelocityDecay={0.38}
        // Called when simulation stops — set up lighting & custom forces
        onEngineStop={setupEngine}
      />

      {/* ── Search + controls overlay ── */}
      <div
        style={{
          position: 'absolute',
          top: '0.75rem',
          left: '0.75rem',
          right: '0.75rem',
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'flex-start',
          pointerEvents: 'none',
          gap: '0.75rem',
        }}
      >
        <div style={{ pointerEvents: 'all' }}>
          <SearchBar nodes={filteredNodes} onSelect={zoomToNode} />
        </div>

        <div style={{ display: 'flex', gap: '0.375rem', pointerEvents: 'all' }}>
          <Btn title="Reset camera" onClick={resetCamera}>⟳ Reset</Btn>
          <Btn title="Zoom to fit all nodes" onClick={() => fgRef.current?.zoomToFit(600, 40)}>
            ⊞ Fit
          </Btn>
        </div>
      </div>

      {/* ── Time-axis label ── */}
      <div
        style={{
          position: 'absolute',
          right: '0.75rem',
          top: '50%',
          transform: 'translateY(-50%)',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          gap: '0.375rem',
          pointerEvents: 'none',
        }}
      >
        <span style={{ fontSize: '0.625rem', color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.08em', writingMode: 'vertical-rl', userSelect: 'none' }}>
          Beginning
        </span>
        <div
          style={{
            width: '2px',
            height: '4rem',
            background: 'linear-gradient(to bottom, var(--color-accent), transparent)',
            borderRadius: '1px',
          }}
        />
        <span style={{ fontSize: '0.625rem', color: 'var(--color-text-muted)', letterSpacing: '0.05em', writingMode: 'vertical-rl', userSelect: 'none' }}>
          ↓ Time
        </span>
        <div
          style={{
            width: '2px',
            height: '4rem',
            background: 'linear-gradient(to bottom, transparent, var(--color-text-muted))',
            borderRadius: '1px',
          }}
        />
        <span style={{ fontSize: '0.625rem', color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.08em', writingMode: 'vertical-rl', userSelect: 'none' }}>
          End
        </span>
      </div>

      {/* ── Progressive-load footer ── */}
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
            background: 'rgba(13,17,23,0.85)',
            backdropFilter: 'blur(6px)',
            border: '1px solid var(--color-border)',
            borderRadius: '999px',
            fontSize: '0.75rem',
            color: 'var(--color-text-muted)',
            fontFamily: 'var(--font-mono)',
          }}
        >
          <span>
            {graphNodes.length} nodes · {graphLinks.length} edges
            {totalEvents > 0 && ` · events ${shownEvents}/${totalEvents}`}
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
              }}
            >
              + {Math.min(EVENT_PAGE_SIZE, totalEvents - eventLimit)} more events
            </button>
          )}
        </div>
      )}

      {/* ── Geometry + colour legend ── */}
      <GraphLegend3D />
    </div>
  )
}

// ── Toolbar button ─────────────────────────────────────────────────────────────

function Btn({ children, onClick, title }: {
  children: React.ReactNode
  onClick: () => void
  title?: string
}) {
  return (
    <button
      type="button"
      title={title}
      onClick={onClick}
      style={{
        padding: '0.375rem 0.625rem',
        background: 'rgba(13,17,23,0.9)',
        backdropFilter: 'blur(6px)',
        border: '1px solid var(--color-border)',
        borderRadius: '0.375rem',
        color: 'var(--color-text-secondary)',
        fontSize: '0.8125rem',
        cursor: 'pointer',
        lineHeight: 1,
        transition: 'border-color 120ms, color 120ms',
      }}
      onMouseEnter={(e) => {
        const b = e.currentTarget
        b.style.borderColor = 'var(--color-accent)'
        b.style.color = 'var(--color-accent)'
      }}
      onMouseLeave={(e) => {
        const b = e.currentTarget
        b.style.borderColor = 'var(--color-border)'
        b.style.color = 'var(--color-text-secondary)'
      }}
    >
      {children}
    </button>
  )
}

// ── 3D-specific legend (geometry shapes + colours) ─────────────────────────────

const LEGEND_ITEMS = [
  { group: 'Character',      shape: '●', color: GROUP_COLORS.Character      },
  { group: 'Event',          shape: '◆', color: GROUP_COLORS.Event          },
  { group: 'Location',       shape: '■', color: GROUP_COLORS.Location       },
  { group: 'PhysicalObject', shape: '●', color: GROUP_COLORS.PhysicalObject },
  { group: 'AbstractConcept',shape: '●', color: GROUP_COLORS.AbstractConcept},
]

function GraphLegend3D() {
  return (
    <div
      style={{
        position: 'absolute',
        bottom: '0.75rem',
        left: '0.75rem',
        display: 'flex',
        flexDirection: 'column',
        gap: '0.3125rem',
        padding: '0.625rem 0.875rem',
        background: 'rgba(13,17,23,0.85)',
        backdropFilter: 'blur(6px)',
        border: '1px solid var(--color-border)',
        borderRadius: '0.5rem',
      }}
    >
      {LEGEND_ITEMS.map(({ group, shape, color }) => (
        <div key={group} style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
          <span style={{ color, fontSize: '0.875rem', lineHeight: 1 }}>{shape}</span>
          <span style={{ fontSize: '0.6875rem', color: 'var(--color-text-muted)' }}>{group}</span>
        </div>
      ))}
      <div
        style={{
          marginTop: '0.25rem',
          paddingTop: '0.375rem',
          borderTop: '1px solid var(--color-border)',
          fontSize: '0.625rem',
          color: 'var(--color-text-muted)',
        }}
      >
        ● Sphere · ◆ Octahedron · ■ Box
      </div>
    </div>
  )
}
