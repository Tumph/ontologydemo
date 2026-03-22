/**
 * TimelineChart
 *
 * Horizontal swimlane timeline showing the narrative's event structure.
 *
 * Layout:
 *   Left pane  — sticky character name labels (not scrollable horizontally)
 *   Right pane — horizontally + vertically scrollable SVG
 *                  X axis = story_time_order (linear scale, earliest → latest)
 *                  Y axis = one swim lane per character (sorted by event count)
 *
 * Visual elements:
 *   • Events         — circles, color = event type, radius ∝ importance_score
 *   • Participant spans — vertical bar connecting lanes for multi-char events
 *   • Chapter marks  — dashed vertical lines with "Ch.N" labels in header
 *   • Causal arrows  — S-curve bezier paths between cause → effect (orange)
 *   • Play cursor    — animated vertical line sweeping during Play mode
 *   • Selection      — blue ring synced with graphStore.selectedNodeId
 *
 * Toolbar (self-contained at top):
 *   ▶/⏸ · 0.5× 1× 2× speed · chapter range · importance threshold ·
 *   show/hide causal arrows · character filter chips
 *
 * Play mode:
 *   Advances through events in story-time order at PLAY_BASE_MS / speed ms per
 *   event. Scrolls the view to track the current event. Active event gets an
 *   expanding pulse ring (SVG keyframe animation).
 *
 * Stores: graphStore (filteredNodes, filteredEdges, graphData, selectedNodeId,
 *                     selectNode, filters, setChapterRange,
 *                     setImportanceThreshold)
 */

import {
  useRef, useState, useMemo, useEffect, useCallback,
} from 'react'
import { useGraphStore }    from '@/stores'
import { NODE_TYPE_COLORS } from '@/components/graph/graphConstants'
import type { GraphNode }   from '@/types/graph'

// ── Layout constants ──────────────────────────────────────────────────────────

const LABEL_W  = 168  // character label column (px)
const LANE_H   = 62   // swim lane height (px)
const HEADER_H = 44   // chapter header strip height (px)
const PAD_X    = 72   // left/right padding inside scrollable SVG (px)
const MIN_R    = 5    // minimum event circle radius
const MAX_R    = 15   // maximum event circle radius

const PLAY_SPEEDS = ['0.5', '1', '2'] as const
type PlaySpeed = typeof PLAY_SPEEDS[number]
const PLAY_MS: Record<PlaySpeed, number> = { '0.5': 1800, '1': 900, '2': 450 }

// ── Color / size helpers ──────────────────────────────────────────────────────

function evColor(type: string): string {
  return NODE_TYPE_COLORS[type] ?? '#60a5fa'
}

function evRadius(importance: number): number {
  return Math.round(MIN_R + Math.max(0, Math.min(1, importance)) * (MAX_R - MIN_R))
}

const SENTIMENT_COLORS: Record<string, string> = {
  positive: '#3fb950', negative: '#f85149',
  neutral: '#8b949e', mixed: '#d29922', ambivalent: '#c084fc',
}

// ── Internal types ────────────────────────────────────────────────────────────

interface TLEvent {
  id: string; label: string; type: string
  storyTime: number; chapter: number | null; importance: number
  participants: string[]; causesIds: string[]
  excerptText: string | null; description: string
  narrativePhase: string | null; sentiment: string | null
  // layout computed in useMemo
  x: number; laneIndices: number[]
  midY: number; spanMinY: number; spanMaxY: number; r: number
}

interface TLLane    { charId: string; label: string; idx: number; y: number }
interface TLChapter { ch: number; x: number }

// ── SVG path: S-curve bezier (causal arrows) ──────────────────────────────────

function sCurve(x1: number, y1: number, x2: number, y2: number): string {
  const mx = (x1 + x2) / 2
  return `M ${x1} ${y1} C ${mx} ${y1},${mx} ${y2},${x2} ${y2}`
}

// ── SVG animation CSS ─────────────────────────────────────────────────────────

const PULSE_CSS = `
  @keyframes tl-pulse {
    0%   { transform: scale(1.0); opacity: 0.85; }
    100% { transform: scale(3.8); opacity: 0.0;  }
  }
  .tl-play-ring {
    animation: tl-pulse 0.9s ease-out infinite;
    transform-origin: center;
    transform-box: fill-box;
  }
`

// ── Dual-range slider (same design as FilterPanel) ────────────────────────────

function DualRange({
  min, max, low, high, onChange,
}: {
  min: number; max: number; low: number; high: number
  onChange: (lo: number, hi: number) => void
}) {
  if (min >= max) return null
  const span = max - min
  const pL   = ((low  - min) / span) * 100
  const pH   = ((high - min) / span) * 100
  return (
    <div style={{ position: 'relative', height: '20px', minWidth: '96px' }}>
      <div style={{
        position: 'absolute', top: '50%', left: 0, right: 0,
        height: '3px', transform: 'translateY(-50%)',
        background: 'var(--color-bg-overlay)', borderRadius: '2px',
      }} />
      <div style={{
        position: 'absolute', top: '50%',
        left: `${pL}%`, right: `${100 - pH}%`,
        height: '3px', transform: 'translateY(-50%)',
        background: 'var(--color-accent)', borderRadius: '2px',
      }} />
      <input
        type="range" min={min} max={max} value={low}
        onChange={(e) => onChange(Math.min(+e.target.value, high - 1), high)}
        style={{
          position: 'absolute', width: '100%', height: '100%',
          opacity: 0, cursor: 'pointer', margin: 0, padding: 0,
          zIndex: low > max - 2 ? 5 : 3,
        }}
      />
      <input
        type="range" min={min} max={max} value={high}
        onChange={(e) => onChange(low, Math.max(+e.target.value, low + 1))}
        style={{
          position: 'absolute', width: '100%', height: '100%',
          opacity: 0, cursor: 'pointer', margin: 0, padding: 0, zIndex: 4,
        }}
      />
      {[pL, pH].map((p, i) => (
        <div
          key={i}
          style={{
            position: 'absolute', left: `${p}%`, top: '50%',
            transform: 'translate(-50%,-50%)',
            width: '10px', height: '10px', borderRadius: '50%',
            background: 'var(--color-accent)',
            border: '2px solid var(--color-bg-surface)',
            pointerEvents: 'none',
          }}
        />
      ))}
    </div>
  )
}

// ── Event tooltip ─────────────────────────────────────────────────────────────

function EventTooltip({
  ev, allNodes, pos,
}: {
  ev: TLEvent; allNodes: GraphNode[]; pos: { x: number; y: number }
}) {
  const color        = evColor(ev.type)
  const participants = ev.participants
    .map((id) => allNodes.find((n) => n.id === id)?.label ?? id)
    .slice(0, 6)

  const left = pos.x + 16 + 290 > window.innerWidth  ? pos.x - 304 : pos.x + 16
  const top  = pos.y + 16 + 230 > window.innerHeight ? pos.y - 244 : pos.y + 16

  return (
    <div style={{
      position: 'fixed', top, left,
      zIndex: 1000,
      background: 'var(--color-bg-elevated)',
      border: '1px solid var(--color-border)',
      borderRadius: '0.5rem',
      padding: '0.625rem 0.75rem',
      maxWidth: '290px',
      boxShadow: '0 8px 24px rgba(0,0,0,0.55)',
      fontSize: '0.75rem',
      pointerEvents: 'none',
    }}>
      <div style={{
        fontWeight: 600, fontSize: '0.8125rem',
        color: 'var(--color-text-primary)',
        marginBottom: '0.3rem', lineHeight: 1.3,
      }}>
        {ev.label}
      </div>

      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.3rem', marginBottom: '0.375rem' }}>
        <span style={{
          padding: '0.1rem 0.4rem', borderRadius: '9999px',
          fontSize: '0.625rem', fontWeight: 600,
          background: color + '22', color, border: `1px solid ${color}44`,
        }}>
          {ev.type.replace(/([A-Z])/g, ' $1').trim()}
        </span>
        {ev.chapter != null && (
          <span style={{ fontSize: '0.6875rem', color: 'var(--color-text-secondary)' }}>
            Ch.{ev.chapter}
          </span>
        )}
        {ev.narrativePhase && (
          <span style={{ fontSize: '0.6875rem', color: 'var(--color-text-muted)' }}>
            {ev.narrativePhase.replace(/_/g, ' ')}
          </span>
        )}
        {ev.sentiment && (
          <span style={{
            fontSize: '0.6875rem',
            color: SENTIMENT_COLORS[ev.sentiment] ?? '#8b949e',
          }}>
            {ev.sentiment}
          </span>
        )}
        <span style={{
          fontSize: '0.6875rem', color: 'var(--color-text-muted)', marginLeft: 'auto',
        }}>
          imp. {(ev.importance * 10).toFixed(1)}
        </span>
      </div>

      {ev.description && (
        <p style={{
          margin: '0 0 0.375rem',
          color: 'var(--color-text-secondary)', lineHeight: 1.5,
        }}>
          {ev.description.length > 130
            ? ev.description.slice(0, 130) + '…'
            : ev.description}
        </p>
      )}

      {ev.excerptText && (
        <p style={{
          margin: '0 0 0.375rem', fontStyle: 'italic',
          color: 'var(--color-text-muted)',
          borderLeft: '2px solid var(--color-border)',
          paddingLeft: '0.5rem', lineHeight: 1.5,
        }}>
          "{ev.excerptText.length > 110
              ? ev.excerptText.slice(0, 110) + '…'
              : ev.excerptText}"
        </p>
      )}

      {participants.length > 0 && (
        <div style={{ color: 'var(--color-text-muted)', fontSize: '0.6875rem' }}>
          {participants.join(' · ')}
          {ev.participants.length > 6 && ` +${ev.participants.length - 6}`}
        </div>
      )}
    </div>
  )
}

// ── Main component ────────────────────────────────────────────────────────────

export default function TimelineChart() {
  // ── Store bindings ─────────────────────────────────────────────────────────
  const graphData              = useGraphStore((s) => s.graphData)
  const filteredNodes          = useGraphStore((s) => s.filteredNodes)
  const filters                = useGraphStore((s) => s.filters)
  const selectedNodeId         = useGraphStore((s) => s.selectedNodeId)
  const selectNode             = useGraphStore((s) => s.selectNode)
  const setChapterRange        = useGraphStore((s) => s.setChapterRange)
  const setImportanceThreshold = useGraphStore((s) => s.setImportanceThreshold)

  // ── Local state ────────────────────────────────────────────────────────────
  const [playing,     setPlaying]    = useState(false)
  const [playSpeed,   setPlaySpeed]  = useState<PlaySpeed>('1')
  const [playIndex,   setPlayIndex]  = useState(0)
  const [hiddenChars, setHiddenChars]= useState<Set<string>>(new Set())
  const [showCausal,  setShowCausal] = useState(true)
  const [hoveredId,   setHoveredId]  = useState<string | null>(null)
  const [tooltipPos,  setTooltipPos] = useState({ x: 0, y: 0 })
  const [containerW,  setContainerW] = useState(1000)

  // ── Refs ───────────────────────────────────────────────────────────────────
  const scrollRef    = useRef<HTMLDivElement>(null)
  const leftRef      = useRef<HTMLDivElement>(null)
  const containerRef = useRef<HTMLDivElement>(null)
  const timerRef     = useRef<ReturnType<typeof setInterval> | null>(null)

  // ── Container width (resize observer) ─────────────────────────────────────
  useEffect(() => {
    const el = containerRef.current
    if (!el) return
    const ro = new ResizeObserver(([entry]) => setContainerW(entry.contentRect.width))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  // ── Layout computation ─────────────────────────────────────────────────────
  const layout = useMemo(() => {
    const allNodes = graphData?.nodes ?? []

    // -- Events from filteredNodes
    const rawEvents = filteredNodes
      .filter((n) => n.group === 'Event')
      .map<TLEvent>((n) => {
        const p = n.properties ?? {}
        return {
          id:             n.id,
          label:          n.label,
          type:           n.type,
          storyTime:      Number(p.story_time_order ?? 0),
          chapter:        p.chapter != null ? Number(p.chapter) : null,
          importance:     Number(p.importance_score ?? 0),
          participants:   Array.isArray(p.participants)  ? (p.participants as string[])  : [],
          causesIds:      Array.isArray(p.causes)        ? (p.causes       as string[])  : [],
          excerptText:    typeof p.excerpt_text    === 'string' ? p.excerpt_text    : null,
          description:    typeof p.description     === 'string' ? p.description     : '',
          narrativePhase: typeof p.narrative_phase === 'string' ? p.narrative_phase : null,
          sentiment:      typeof p.sentiment       === 'string' ? p.sentiment       : null,
          x: 0, laneIndices: [], midY: 0, spanMinY: 0, spanMaxY: 0, r: 0,
        }
      })
      .sort((a, b) => a.storyTime - b.storyTime)

    const empty = {
      events:      [] as TLEvent[],
      lanes:       [] as TLLane[],
      chapters:    [] as TLChapter[],
      causalPaths: [] as { id: string; d: string }[],
      totalWidth: 800, totalHeight: HEADER_H + LANE_H,
      minCh: 1, maxCh: 1, allNodes,
    }
    if (rawEvents.length === 0) return empty

    // -- Character lanes (sorted: most events first)
    const charCount = new Map<string, number>()
    for (const ev of rawEvents) {
      for (const cid of ev.participants) charCount.set(cid, (charCount.get(cid) ?? 0) + 1)
    }

    const charNodes = filteredNodes
      .filter(
        (n) => n.group === 'Character' && charCount.has(n.id) && !hiddenChars.has(n.id),
      )
      .sort((a, b) => {
        const d = (charCount.get(b.id) ?? 0) - (charCount.get(a.id) ?? 0)
        return d !== 0 ? d : a.label.localeCompare(b.label)
      })

    const charToLane = new Map(charNodes.map((c, i) => [c.id, i]))
    const lanes: TLLane[] = charNodes.map((c, i) => ({
      charId: c.id,
      label:  c.label,
      idx:    i,
      y:      HEADER_H + i * LANE_H + LANE_H / 2,
    }))
    const numLanes = Math.max(1, lanes.length)

    // -- X scale
    const minT  = rawEvents[0].storyTime
    const maxT  = rawEvents[rawEvents.length - 1].storyTime
    const range = maxT - minT || 1

    const availW   = Math.max(600, containerW - LABEL_W)
    const naturalW = range * 90 + 2 * PAD_X
    const contentW = Math.max(availW, naturalW)
    const xScale   = (t: number) =>
      PAD_X + ((t - minT) / range) * (contentW - 2 * PAD_X)

    const totalWidth  = contentW
    const totalHeight = HEADER_H + numLanes * LANE_H

    // -- Event layout positions
    const events: TLEvent[] = rawEvents.map((ev) => {
      const x = xScale(ev.storyTime)
      const r = evRadius(ev.importance)

      const laneIndices = ev.participants
        .map((cid) => charToLane.get(cid))
        .filter((li): li is number => li !== undefined)
        .sort((a, b) => a - b)

      if (laneIndices.length === 0) {
        return {
          ...ev, x, r, laneIndices: [],
          midY: HEADER_H + LANE_H / 2,
          spanMinY: HEADER_H + LANE_H / 2,
          spanMaxY: HEADER_H + LANE_H / 2,
        }
      }

      const top    = laneIndices[0]
      const bottom = laneIndices[laneIndices.length - 1]
      const mid    = laneIndices[Math.floor(laneIndices.length / 2)]

      return {
        ...ev, x, r, laneIndices,
        midY:    HEADER_H + mid    * LANE_H + LANE_H / 2,
        spanMinY: HEADER_H + top    * LANE_H + r + 4,
        spanMaxY: HEADER_H + bottom * LANE_H + LANE_H - r - 4,
      }
    })

    // -- Chapter boundary marks
    const chapterMin = new Map<number, number>()
    for (const ev of events) {
      if (ev.chapter == null) continue
      const cur = chapterMin.get(ev.chapter)
      if (cur === undefined || ev.storyTime < cur) chapterMin.set(ev.chapter, ev.storyTime)
    }
    const chapters: TLChapter[] = [...chapterMin.entries()]
      .sort((a, b) => a[0] - b[0])
      .map(([ch, t]) => ({ ch, x: xScale(t) }))

    const allChs = [...chapterMin.keys()]
    const minCh  = allChs.length ? Math.min(...allChs) : 1
    const maxCh  = allChs.length ? Math.max(...allChs) : 1

    // -- Causal arrow paths
    const eventById = new Map(events.map((e) => [e.id, e]))
    const causalPaths: { id: string; d: string }[] = []
    for (const ev of events) {
      for (const tid of ev.causesIds) {
        const target = eventById.get(tid)
        if (target) {
          causalPaths.push({
            id: `${ev.id}-->${tid}`,
            d:  sCurve(ev.x, ev.midY, target.x, target.midY),
          })
        }
      }
    }

    return {
      events, lanes, chapters, causalPaths,
      totalWidth, totalHeight, minCh, maxCh, allNodes,
    }
  }, [filteredNodes, graphData, hiddenChars, containerW])

  const { events, lanes, chapters, causalPaths, totalWidth, totalHeight, minCh, maxCh, allNodes } = layout

  // ── Play timer ─────────────────────────────────────────────────────────────
  useEffect(() => {
    if (timerRef.current) { clearInterval(timerRef.current); timerRef.current = null }
    if (!playing) return

    timerRef.current = setInterval(() => {
      setPlayIndex((prev) => {
        const next = prev + 1
        if (next >= events.length) { setPlaying(false); return prev }
        return next
      })
    }, PLAY_MS[playSpeed])

    return () => { if (timerRef.current) clearInterval(timerRef.current) }
  }, [playing, playSpeed, events.length])

  // ── Scroll to current event during play ────────────────────────────────────
  useEffect(() => {
    const ev = events[playIndex]
    if (!ev || !scrollRef.current) return
    const el = scrollRef.current
    el.scrollTo({ left: Math.max(0, ev.x - el.clientWidth / 2), behavior: 'smooth' })
  }, [playIndex]) // narrow deps intentional — events stable during playback

  // ── Scroll to externally-selected node ─────────────────────────────────────
  useEffect(() => {
    if (!selectedNodeId || !scrollRef.current) return
    const ev = events.find((e) => e.id === selectedNodeId)
    if (!ev) return
    const el = scrollRef.current
    el.scrollTo({ left: Math.max(0, ev.x - el.clientWidth / 2), behavior: 'smooth' })
  }, [selectedNodeId, events])

  // ── Vertical scroll sync ────────────────────────────────────────────────────
  const syncScroll = useCallback(() => {
    if (leftRef.current && scrollRef.current) {
      leftRef.current.scrollTop = scrollRef.current.scrollTop
    }
  }, [])

  // ── Hover ──────────────────────────────────────────────────────────────────
  const onEnter = useCallback((ev: TLEvent, e: React.MouseEvent) => {
    setHoveredId(ev.id)
    setTooltipPos({ x: e.clientX, y: e.clientY })
  }, [])
  const onMove  = useCallback((e: React.MouseEvent) => {
    setTooltipPos({ x: e.clientX, y: e.clientY })
  }, [])
  const onLeave = useCallback(() => setHoveredId(null), [])

  // ── Play controls ──────────────────────────────────────────────────────────
  const togglePlay = () => {
    if (playing) {
      setPlaying(false)
    } else {
      if (playIndex >= events.length - 1) setPlayIndex(0)
      setPlaying(true)
    }
  }

  // ── Character filter ───────────────────────────────────────────────────────
  const allCharNodes = useMemo(
    () => filteredNodes.filter((n) => n.group === 'Character')
           .sort((a, b) => a.label.localeCompare(b.label)),
    [filteredNodes],
  )

  const toggleChar = useCallback((id: string) => {
    setHiddenChars((prev) => {
      const s = new Set(prev)
      if (s.has(id)) s.delete(id); else s.add(id)
      return s
    })
  }, [])

  // ── Derived display values ─────────────────────────────────────────────────
  const chLow  = filters.chapterRange?.[0] ?? minCh
  const chHigh = filters.chapterRange?.[1] ?? maxCh

  const playEvent    = events[playIndex]
  const hoveredEvent = hoveredId ? events.find((e) => e.id === hoveredId) ?? null : null

  // ── Empty / loading states ─────────────────────────────────────────────────
  if (!graphData) {
    return (
      <div style={{
        display: 'flex', alignItems: 'center', justifyContent: 'center',
        height: '100%', color: 'var(--color-text-secondary)', fontSize: '0.875rem',
      }}>
        Loading…
      </div>
    )
  }

  if (events.length === 0) {
    const isFiltered =
      filters.chapterRange !== null ||
      filters.importanceThreshold > 0 ||
      hiddenChars.size > 0

    return (
      <div style={{
        display: 'flex', alignItems: 'center', justifyContent: 'center',
        height: '100%', flexDirection: 'column', gap: '0.75rem',
        padding: '2rem',
      }}>
        <span style={{ fontSize: '2rem', opacity: 0.2 }}>◎</span>
        <p style={{ margin: 0, color: 'var(--color-text-primary)', fontSize: '0.875rem', fontWeight: 500 }}>
          {isFiltered ? 'No events match your filters' : 'No events to display'}
        </p>
        <p style={{
          margin: 0,
          color: 'var(--color-text-muted)',
          fontSize: '0.75rem',
          lineHeight: 1.65,
          textAlign: 'center',
          maxWidth: '22rem',
        }}>
          {filters.chapterRange !== null && 'Try widening the chapter range. '}
          {filters.importanceThreshold > 0 && 'Lower the importance threshold to reveal minor events. '}
          {hiddenChars.size > 0 && 'Some characters are hidden — re-enable them to see their events. '}
          {!isFiltered && 'The novel\'s events will appear here once extraction is complete.'}
        </p>
        {isFiltered && (
          <button
            onClick={() => {
              setChapterRange(null)
              setImportanceThreshold(0)
              setHiddenChars(new Set())
            }}
            style={{
              padding: '0.3rem 0.75rem',
              background: 'transparent',
              border: '1px solid rgba(200,146,42,0.3)',
              borderRadius: '4px',
              color: 'var(--color-accent)',
              fontSize: '0.75rem',
              cursor: 'pointer',
            }}
          >
            Clear timeline filters
          </button>
        )}
      </div>
    )
  }

  // ── Render ─────────────────────────────────────────────────────────────────
  return (
    <div
      ref={containerRef}
      style={{ display: 'flex', flexDirection: 'column', height: '100%', overflow: 'hidden' }}
    >

      {/* ── Toolbar ───────────────────────────────────────────────────────── */}
      <div style={{
        flexShrink: 0,
        display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '0.625rem',
        padding: '0.5rem 0.875rem',
        background: 'var(--color-bg-surface)',
        borderBottom: '1px solid var(--color-border)',
        fontSize: '0.8125rem',
      }}>

        {/* ▶ / ⏸ button */}
        <button
          onClick={togglePlay}
          title={playing ? 'Pause' : 'Play — watch the story unfold event by event'}
          style={{
            width: '2rem', height: '2rem', borderRadius: '50%', flexShrink: 0,
            display: 'flex', alignItems: 'center', justifyContent: 'center',
            background: playing ? 'var(--color-accent)' : 'var(--color-bg-elevated)',
            border: `1px solid ${playing ? 'var(--color-accent)' : 'var(--color-border)'}`,
            color: playing ? '#0d1117' : 'var(--color-text-primary)',
            cursor: 'pointer', fontSize: '0.8125rem',
            transition: 'all 150ms',
          }}
        >
          {playing ? '⏸' : '▶'}
        </button>

        {/* Speed */}
        <div style={{
          display: 'flex', gap: 0,
          background: 'var(--color-bg-elevated)',
          border: '1px solid var(--color-border)',
          borderRadius: '0.375rem', overflow: 'hidden',
        }}>
          {PLAY_SPEEDS.map((s) => (
            <button
              key={s}
              onClick={() => setPlaySpeed(s)}
              style={{
                padding: '0.2rem 0.5rem', border: 'none',
                background: playSpeed === s ? 'var(--color-accent-muted)' : 'transparent',
                color: playSpeed === s ? 'var(--color-accent)' : 'var(--color-text-muted)',
                fontSize: '0.75rem', cursor: 'pointer',
                fontWeight: playSpeed === s ? 600 : 400,
                transition: 'all 120ms',
              }}
            >
              {s}×
            </button>
          ))}
        </div>

        {/* Progress / total */}
        <span style={{
          fontSize: '0.75rem', color: 'var(--color-text-muted)',
          minWidth: '8rem', flexShrink: 0,
        }}>
          {playing || playIndex > 0
            ? `Event ${playIndex + 1} / ${events.length}`
            : `${events.length} events · ${lanes.length} chars`}
        </span>

        {/* Reset button (only when playhead is not at start) */}
        {(playing || playIndex > 0) && (
          <button
            onClick={() => { setPlaying(false); setPlayIndex(0) }}
            style={{
              padding: '0.2rem 0.5rem', fontSize: '0.75rem',
              border: '1px solid var(--color-border)', borderRadius: '0.375rem',
              background: 'transparent', color: 'var(--color-text-muted)',
              cursor: 'pointer',
            }}
          >
            ↺
          </button>
        )}

        {/* Separator */}
        <div style={{ width: '1px', alignSelf: 'stretch', background: 'var(--color-border)', margin: '0 0.125rem' }} />

        {/* Chapter range */}
        {maxCh > minCh && (
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
            <span style={{ fontSize: '0.75rem', color: 'var(--color-text-secondary)', whiteSpace: 'nowrap' }}>
              Ch.&thinsp;{chLow}–{chHigh}
            </span>
            <DualRange
              min={minCh} max={maxCh} low={chLow} high={chHigh}
              onChange={(lo, hi) =>
                setChapterRange(lo === minCh && hi === maxCh ? null : [lo, hi])
              }
            />
          </div>
        )}

        {/* Importance threshold */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
          <span style={{ fontSize: '0.75rem', color: 'var(--color-text-muted)', whiteSpace: 'nowrap' }}>
            Imp.
          </span>
          <input
            type="range" min={0} max={1} step={0.05}
            value={filters.importanceThreshold}
            onChange={(e) => setImportanceThreshold(+e.target.value)}
            style={{ width: '68px', accentColor: 'var(--color-accent)', cursor: 'pointer' }}
          />
          <span style={{ fontSize: '0.75rem', color: 'var(--color-text-secondary)', minWidth: '2rem' }}>
            {filters.importanceThreshold > 0
              ? (filters.importanceThreshold * 10).toFixed(1)
              : 'off'}
          </span>
        </div>

        {/* Causal arrows toggle */}
        <button
          onClick={() => setShowCausal((v) => !v)}
          style={{
            padding: '0.2rem 0.5rem', fontSize: '0.75rem',
            border: `1px solid ${showCausal ? '#f9731655' : 'var(--color-border)'}`,
            borderRadius: '0.375rem',
            background: showCausal ? '#f9731614' : 'transparent',
            color: showCausal ? '#f97316' : 'var(--color-text-muted)',
            cursor: 'pointer', transition: 'all 120ms', whiteSpace: 'nowrap',
          }}
        >
          ⟶ causes
        </button>
      </div>

      {/* ── Character filter chips ─────────────────────────────────────────── */}
      {allCharNodes.length > 0 && (
        <div style={{
          flexShrink: 0,
          display: 'flex', gap: '0.3rem', overflowX: 'auto',
          padding: '0.375rem 0.875rem',
          background: 'var(--color-bg-surface)',
          borderBottom: '1px solid var(--color-border)',
          alignItems: 'center',
        }}>
          <span style={{
            fontSize: '0.625rem', fontWeight: 600, letterSpacing: '0.08em',
            color: 'var(--color-text-muted)', textTransform: 'uppercase',
            flexShrink: 0, marginRight: '0.25rem',
          }}>
            Lanes
          </span>

          {allCharNodes.map((c) => {
            const hidden = hiddenChars.has(c.id)
            return (
              <button
                key={c.id}
                onClick={() => toggleChar(c.id)}
                style={{
                  padding: '0.175rem 0.5rem', flexShrink: 0,
                  border: `1px solid ${hidden ? 'var(--color-border)' : '#818cf870'}`,
                  borderRadius: '9999px',
                  background: hidden ? 'transparent' : '#818cf818',
                  color: hidden ? 'var(--color-text-muted)' : '#818cf8',
                  fontSize: '0.6875rem', cursor: 'pointer',
                  transition: 'all 120ms',
                  textDecoration: hidden ? 'line-through' : 'none',
                  opacity: hidden ? 0.6 : 1,
                }}
              >
                {c.label}
              </button>
            )
          })}

          {hiddenChars.size > 0 && (
            <button
              onClick={() => setHiddenChars(new Set())}
              style={{
                padding: '0.175rem 0.5rem', flexShrink: 0,
                border: '1px solid var(--color-border)', borderRadius: '9999px',
                background: 'transparent', color: 'var(--color-text-muted)',
                fontSize: '0.6875rem', cursor: 'pointer',
              }}
            >
              Show all
            </button>
          )}
        </div>
      )}

      {/* ── Chart area ────────────────────────────────────────────────────── */}
      <div style={{ flex: 1, display: 'flex', overflow: 'hidden' }}>

        {/* Left: sticky character label column */}
        <div
          ref={leftRef}
          style={{
            width: `${LABEL_W}px`, flexShrink: 0,
            overflowY: 'hidden',
            borderRight: '1px solid var(--color-border)',
            background: 'var(--color-bg-surface)',
          }}
        >
          <svg
            width={LABEL_W}
            height={totalHeight}
            style={{ display: 'block' }}
          >
            {/* Header cell */}
            <rect x={0} y={0} width={LABEL_W} height={HEADER_H}
              fill="var(--color-bg-elevated)" />
            <text
              x={LABEL_W / 2} y={HEADER_H / 2 + 4}
              textAnchor="middle"
              fill="var(--color-text-muted)"
              fontSize={10} fontWeight={600}
              fontFamily="var(--font-sans)"
              letterSpacing="0.07em"
            >
              CHARACTERS
            </text>

            {/* Lane labels */}
            {lanes.map((lane, i) => (
              <g key={lane.charId}>
                <rect
                  x={0} y={HEADER_H + i * LANE_H}
                  width={LABEL_W} height={LANE_H}
                  fill={i % 2 === 0 ? 'transparent' : 'rgba(255,255,255,0.02)'}
                />
                {/* Left accent bar */}
                <rect
                  x={0} y={HEADER_H + i * LANE_H + LANE_H / 2 - 10}
                  width={3} height={20} rx={1.5}
                  fill="#818cf8" opacity={0.4}
                />
                <text
                  x={LABEL_W - 12} y={lane.y + 4}
                  textAnchor="end"
                  fill="var(--color-text-secondary)"
                  fontSize={12}
                  fontFamily="var(--font-sans)"
                >
                  {lane.label.length > 17 ? lane.label.slice(0, 16) + '…' : lane.label}
                </text>
              </g>
            ))}
          </svg>
        </div>

        {/* Right: scrollable timeline SVG */}
        <div
          ref={scrollRef}
          style={{ flex: 1, overflow: 'auto', position: 'relative' }}
          onScroll={syncScroll}
        >
          <svg
            width={totalWidth}
            height={totalHeight}
            style={{ display: 'block' }}
          >
            {/* SVG animation styles */}
            <style>{PULSE_CSS}</style>

            <defs>
              {/* Arrowhead marker for causal edges */}
              <marker
                id="tl-arrow"
                markerWidth={8} markerHeight={8}
                refX={7} refY={3} orient="auto"
              >
                <path d="M0,0 L0,6 L8,3 z" fill="#f97316" opacity={0.75} />
              </marker>
            </defs>

            {/* ── Lane backgrounds ─────────────────────────────────────────── */}
            {lanes.map((lane, i) => (
              <rect
                key={lane.charId + '-bg'}
                x={0} y={HEADER_H + i * LANE_H}
                width={totalWidth} height={LANE_H}
                fill={i % 2 === 0 ? 'transparent' : 'rgba(255,255,255,0.018)'}
              />
            ))}

            {/* Lane divider lines */}
            {lanes.map((lane, i) => (
              <line
                key={lane.charId + '-div'}
                x1={0} y1={HEADER_H + i * LANE_H}
                x2={totalWidth} y2={HEADER_H + i * LANE_H}
                stroke="var(--color-border-subtle)" strokeWidth={0.5}
              />
            ))}
            <line
              x1={0} y1={totalHeight} x2={totalWidth} y2={totalHeight}
              stroke="var(--color-border-subtle)" strokeWidth={0.5}
            />

            {/* ── Chapter marks ─────────────────────────────────────────────── */}
            {chapters.map((ch, ci) => (
              <g key={ch.ch}>
                <line
                  x1={ch.x} y1={0} x2={ch.x} y2={totalHeight}
                  stroke="var(--color-border)"
                  strokeWidth={ci === 0 ? 1 : 0.75}
                  strokeDasharray={ci === 0 ? undefined : '3 6'}
                  opacity={0.55}
                />
                {/* Label pill */}
                <rect
                  x={ch.x + 3} y={5} width={30} height={16} rx={3}
                  fill="var(--color-bg-elevated)"
                  stroke="var(--color-border-subtle)" strokeWidth={0.5}
                />
                <text
                  x={ch.x + 9} y={17.5}
                  fill="var(--color-text-muted)"
                  fontSize={9} fontWeight={600} fontFamily="var(--font-sans)"
                >
                  Ch.{ch.ch}
                </text>
              </g>
            ))}

            {/* ── Causal arrows ────────────────────────────────────────────── */}
            {showCausal && causalPaths.map((cp) => (
              <path
                key={cp.id} d={cp.d}
                fill="none" stroke="#f97316"
                strokeWidth={1.5} strokeDasharray="5 4"
                opacity={0.38} markerEnd="url(#tl-arrow)"
              />
            ))}

            {/* ── Multi-participant vertical spans ─────────────────────────── */}
            {events.map((ev) =>
              ev.laneIndices.length > 1 ? (
                <line
                  key={ev.id + '-span'}
                  x1={ev.x} y1={ev.spanMinY}
                  x2={ev.x} y2={ev.spanMaxY}
                  stroke={evColor(ev.type)}
                  strokeWidth={2.5} opacity={0.32}
                />
              ) : null,
            )}

            {/* ── Event circles ────────────────────────────────────────────── */}
            {events.map((ev, idx) => {
              const color      = evColor(ev.type)
              const isSelected = selectedNodeId === ev.id
              const isHead     = idx === playIndex && (playing || playIndex > 0)
              const isPast     = playing && idx < playIndex

              return (
                <g
                  key={ev.id}
                  transform={`translate(${ev.x},${ev.midY})`}
                  style={{ cursor: 'pointer' }}
                  opacity={isPast ? 0.35 : 1}
                  onMouseEnter={(e) => onEnter(ev, e)}
                  onMouseMove={onMove}
                  onMouseLeave={onLeave}
                  onClick={() => {
                    selectNode(ev.id)
                    if (playing) setPlaying(false)
                  }}
                >
                  {/* Expanding pulse ring — play head */}
                  {isHead && (
                    <circle
                      r={ev.r}
                      fill="none" stroke="white" strokeWidth={2}
                      className="tl-play-ring"
                    />
                  )}
                  {/* Selection outer glow */}
                  {isSelected && (
                    <circle r={ev.r + 9} fill="none"
                      stroke="var(--color-accent)" strokeWidth={1} opacity={0.22} />
                  )}
                  {/* Selection ring */}
                  {isSelected && (
                    <circle r={ev.r + 4} fill="none"
                      stroke="var(--color-accent)" strokeWidth={2} opacity={0.9} />
                  )}
                  {/* Main filled circle */}
                  <circle r={ev.r} fill={color} opacity={0.88} />
                  {/* Subtle inner highlight */}
                  {ev.r >= 9 && (
                    <circle r={2.5} fill="rgba(255,255,255,0.27)" cy={-ev.r * 0.28} />
                  )}
                </g>
              )
            })}

            {/* ── Play cursor (vertical line at current event) ─────────────── */}
            {(playing || playIndex > 0) && playEvent && (
              <line
                x1={playEvent.x} y1={HEADER_H}
                x2={playEvent.x} y2={totalHeight}
                stroke="var(--color-accent)" strokeWidth={1.5} opacity={0.5}
                strokeDasharray="2 4"
              />
            )}
          </svg>

          {/* Floating tooltip (fixed so it escapes SVG overflow clipping) */}
          {hoveredEvent && (
            <EventTooltip
              ev={hoveredEvent}
              allNodes={allNodes}
              pos={tooltipPos}
            />
          )}
        </div>
      </div>
    </div>
  )
}
