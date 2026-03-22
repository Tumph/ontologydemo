/**
 * ProgressTracker — mission-control processing view.
 *
 * Connects to WS /api/v1/novels/{novelId}/ws and renders:
 *   - Phase pipeline (Parsing → Extracting → Resolving → Building → Done)
 *   - Large chapter counter + current step label
 *   - Animated shimmer progress bar with percentage
 *   - Live entity count badges (characters / events / relationships)
 *   - Auto-scrolling monospace event log
 *   - Estimated time remaining (derived from elapsed_ms / chapters_done)
 *
 * Falls back to polling GET /status every 2 s when WS is unavailable.
 *
 * Stores: novelStore (processingStatus, progressLog, wsConnected)
 * Hooks:  useNovelWebSocket, useNovelStatus
 *
 * Props:
 *   novelId — novel currently being processed
 */

import { useEffect, useRef, useMemo } from 'react'
import { useNovelStore } from '@/stores'
import { useNovelWebSocket, useNovelStatus } from '@/hooks'
import type { ProgressLogEntry } from '@/stores/novelStore'

// ── Phase pipeline definition ─────────────────────────────────────────────────

type PhaseId = 'parsing' | 'extracting' | 'resolving' | 'building' | 'complete'

const PHASES: { id: PhaseId; label: string; steps: string[] }[] = [
  { id: 'parsing',    label: 'Parsing',     steps: ['chunking', 'pending']                                                                                        },
  { id: 'extracting', label: 'Extracting',  steps: ['extracting', 'extracting_locations', 'extracting_characters', 'extracting_events', 'extracting_relationships'] },
  { id: 'resolving',  label: 'Resolving',   steps: ['resolving']                                                                                                   },
  { id: 'building',   label: 'Building',    steps: ['building_graph']                                                                                              },
  { id: 'complete',   label: 'Complete',    steps: ['complete']                                                                                                    },
]

const STEP_LABELS: Record<string, string> = {
  pending:                   'Initializing',
  chunking:                  'Parsing chapters',
  extracting:                'Processing chapters',
  extracting_locations:      'Extracting locations',
  extracting_characters:     'Extracting characters',
  extracting_events:         'Extracting events',
  extracting_relationships:  'Mapping relationships',
  resolving:                 'Resolving entity references',
  building_graph:            'Building knowledge graph',
  complete:                  'Extraction complete',
}

function stepLabel(step: string | null | undefined): string {
  if (!step) return 'Initializing'
  return STEP_LABELS[step] ?? step.replace(/_/g, ' ')
}

function phaseForStep(step: string | null | undefined): PhaseId {
  if (!step) return 'parsing'
  for (const phase of PHASES) {
    if (phase.steps.includes(step)) return phase.id
  }
  return 'parsing'
}

// ── ETA formatter ─────────────────────────────────────────────────────────────

function formatEta(ms: number): string {
  if (ms < 30_000) return 'almost done'
  const totalSec = Math.round(ms / 1000)
  const m = Math.floor(totalSec / 60)
  const s = totalSec % 60
  if (m === 0) return `~${s}s remaining`
  if (s === 0) return `~${m}m remaining`
  return `~${m}m ${s}s remaining`
}

// ── Log entry renderer ────────────────────────────────────────────────────────

function LogLine({ entry, isNew }: { entry: ProgressLogEntry; isNew: boolean }) {
  const time = new Date(entry.timestamp).toLocaleTimeString('en', {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  })

  const isChapterLine = entry.chapter !== null
  const entityParts: string[] = []
  const ec = entry.entity_counts ?? {}
  if (ec.characters)    entityParts.push(`${ec.characters} char`)
  if (ec.events)        entityParts.push(`${ec.events} event`)
  if (ec.relationships) entityParts.push(`${ec.relationships} rel`)
  if (ec.locations)     entityParts.push(`${ec.locations} loc`)

  return (
    <div
      style={{
        display: 'grid',
        gridTemplateColumns: '6rem 1fr',
        gap: '0.75rem',
        padding: '0.25rem 0',
        animation: isNew ? 'slide-in-up 220ms ease both' : undefined,
        borderBottom: '1px solid rgba(48,54,61,0.4)',
      }}
    >
      {/* Timestamp */}
      <span style={{ color: 'var(--color-text-muted)', fontSize: '0.75rem', paddingTop: '0.0625rem' }}>
        {time}
      </span>

      {/* Message */}
      <div>
        <span
          style={{
            color: isChapterLine ? 'var(--color-success)' : 'var(--color-accent)',
            fontSize: '0.8125rem',
          }}
        >
          {entry.message || stepLabel(entry.stage)}
        </span>
        {entityParts.length > 0 && isChapterLine && (
          <span style={{ color: 'var(--color-text-muted)', fontSize: '0.75rem', marginLeft: '0.75rem' }}>
            {entityParts.join('  ·  ')}
          </span>
        )}
      </div>
    </div>
  )
}

// ── Main component ────────────────────────────────────────────────────────────

interface ProgressTrackerProps {
  novelId: string
}

export default function ProgressTracker({ novelId }: ProgressTrackerProps) {
  const processingStatus = useNovelStore((s) => s.processingStatus)
  const progressLog       = useNovelStore((s) => s.progressLog)
  const wsConnected       = useNovelStore((s) => s.wsConnected)
  const setProcessingStatus = useNovelStore((s) => s.setProcessingStatus)

  // Primary: WebSocket
  useNovelWebSocket(novelId)

  // Fallback: polling — also seeds processingStatus when WS is slow to connect
  const { data: pollData } = useNovelStatus(wsConnected ? null : novelId)
  useEffect(() => {
    if (pollData && !wsConnected) setProcessingStatus(pollData)
  }, [pollData, wsConnected, setProcessingStatus])

  // Auto-scroll log to bottom
  const logRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const el = logRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [progressLog.length])

  // Derived state
  const latest = progressLog[progressLog.length - 1] ?? null
  const currentStep    = processingStatus?.current_step ?? null
  const progress       = processingStatus?.progress ?? 0
  const totalChapters  = latest?.total_chapters ?? 0
  const currentChapter = latest?.chapter ?? null
  const activePhase    = phaseForStep(currentStep)

  // Latest cumulative entity counts
  const entityCounts = latest?.entity_counts ?? {}

  // ETA
  const etaMs = useMemo(() => {
    if (!latest || latest.chapters_done === 0 || latest.total_chapters === 0) return null
    const avg = latest.elapsed_ms / latest.chapters_done
    const remaining = latest.total_chapters - latest.chapters_done
    return remaining > 0 ? remaining * avg : null
  }, [latest])

  const progressPct = Math.round(progress * 100)
  const isFailed    = processingStatus?.status === 'failed'
  const isComplete  = processingStatus?.status === 'complete'

  return (
    <div
      style={{
        width: '100%',
        maxWidth: '52rem',
        display: 'flex',
        flexDirection: 'column',
        gap: '1.5rem',
      }}
    >
      {/* ── Phase pipeline ── */}
      <PhasePipeline activePhase={activePhase} isComplete={isComplete} />

      {/* ── Central status display ── */}
      <div
        style={{
          background: 'var(--color-bg-surface)',
          border: '1px solid var(--color-border)',
          borderRadius: '0.875rem',
          padding: '2rem',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          gap: '0.5rem',
          textAlign: 'center',
        }}
      >
        {/* Chapter counter */}
        <div
          style={{
            fontFamily: 'var(--font-mono)',
            fontSize: 'clamp(2.5rem, 6vw, 4rem)',
            fontWeight: 700,
            color: isFailed
              ? 'var(--color-danger)'
              : isComplete
              ? 'var(--color-success)'
              : 'var(--color-text-primary)',
            lineHeight: 1,
            letterSpacing: '-0.04em',
            transition: 'color 400ms',
          }}
        >
          {isComplete ? '✓' : isFailed ? '✕' : currentChapter !== null ? `${currentChapter}` : '—'}
        </div>

        {/* "of N chapters" label */}
        {!isComplete && !isFailed && totalChapters > 0 && (
          <div style={{ color: 'var(--color-text-muted)', fontSize: '0.875rem', fontFamily: 'var(--font-mono)' }}>
            of {totalChapters} chapter{totalChapters !== 1 ? 's' : ''}
          </div>
        )}

        {/* Current phase label */}
        <div
          style={{
            marginTop: '0.375rem',
            color: isFailed
              ? 'var(--color-danger)'
              : isComplete
              ? 'var(--color-success)'
              : 'var(--color-text-secondary)',
            fontSize: '0.9375rem',
            fontWeight: 500,
            letterSpacing: '0.01em',
          }}
        >
          {isFailed
            ? processingStatus?.error ?? 'Extraction failed'
            : isComplete
            ? 'Extraction complete — opening graph…'
            : stepLabel(currentStep)}
        </div>
      </div>

      {/* ── Progress bar ── */}
      <ProgressBar pct={progressPct} failed={isFailed} complete={isComplete} />

      {/* ── Entity counts + ETA row ── */}
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: '0.75rem',
        }}
      >
        <EntityCounts counts={entityCounts} />
        <div style={{ display: 'flex', alignItems: 'center', gap: '1rem' }}>
          {etaMs !== null && !isComplete && !isFailed && (
            <span
              style={{
                fontSize: '0.8125rem',
                color: 'var(--color-text-muted)',
                fontFamily: 'var(--font-mono)',
              }}
            >
              {formatEta(etaMs)}
            </span>
          )}
          <WsIndicator connected={wsConnected} />
        </div>
      </div>

      {/* ── Log ── */}
      {progressLog.length > 0 && (
        <div
          ref={logRef}
          style={{
            background: 'var(--color-bg-base)',
            border: '1px solid var(--color-border)',
            borderRadius: '0.625rem',
            padding: '0.75rem 1rem',
            fontFamily: 'var(--font-mono)',
            fontSize: '0.8125rem',
            overflowY: 'auto',
            maxHeight: '14rem',
            // Fade top edge to hint at scrollability
            maskImage: progressLog.length > 6
              ? 'linear-gradient(to bottom, transparent 0%, black 2rem, black 100%)'
              : undefined,
          }}
        >
          {progressLog.map((entry, i) => (
            <LogLine
              key={i}
              entry={entry}
              isNew={i === progressLog.length - 1}
            />
          ))}

          {/* Blinking cursor */}
          {!isComplete && !isFailed && (
            <div style={{ paddingTop: '0.375rem', display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
              <span style={{ color: 'var(--color-text-muted)' }}>
                {new Date().toLocaleTimeString('en', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })}
              </span>
              <span
                style={{
                  display: 'inline-block',
                  width: '0.5rem',
                  height: '0.875rem',
                  background: 'var(--color-accent)',
                  animation: 'cursor-blink 1s step-end infinite',
                  verticalAlign: 'middle',
                }}
              />
            </div>
          )}
        </div>
      )}
    </div>
  )
}

// ── Sub-components ────────────────────────────────────────────────────────────

function PhasePipeline({ activePhase, isComplete }: { activePhase: PhaseId; isComplete: boolean }) {
  const effectivePhase = isComplete ? 'complete' : activePhase
  const activeIdx = PHASES.findIndex((p) => p.id === effectivePhase)

  return (
    <div
      style={{
        display: 'flex',
        alignItems: 'center',
        gap: 0,
        padding: '0 0.25rem',
      }}
    >
      {PHASES.map((phase, i) => {
        const isDone   = i < activeIdx
        const isActive = i === activeIdx

        return (
          <div key={phase.id} style={{ display: 'flex', alignItems: 'center', flex: i < PHASES.length - 1 ? 1 : undefined }}>
            {/* Node */}
            <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '0.375rem' }}>
              <div
                style={{
                  width: '1.5rem',
                  height: '1.5rem',
                  borderRadius: '50%',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  fontSize: '0.75rem',
                  fontWeight: 700,
                  background: isDone
                    ? 'rgba(63,185,80,0.15)'
                    : isActive
                    ? 'var(--color-accent-muted)'
                    : 'var(--color-bg-elevated)',
                  border: `1.5px solid ${
                    isDone
                      ? 'var(--color-success)'
                      : isActive
                      ? 'var(--color-accent)'
                      : 'var(--color-border)'
                  }`,
                  color: isDone
                    ? 'var(--color-success)'
                    : isActive
                    ? 'var(--color-accent)'
                    : 'var(--color-text-muted)',
                  animation: isActive ? 'pulse-ring 1.8s ease-out infinite' : undefined,
                  transition: 'all 400ms',
                }}
              >
                {isDone ? '✓' : i + 1}
              </div>
              <span
                style={{
                  fontSize: '0.6875rem',
                  fontWeight: isActive ? 600 : 400,
                  color: isDone
                    ? 'var(--color-success)'
                    : isActive
                    ? 'var(--color-accent)'
                    : 'var(--color-text-muted)',
                  whiteSpace: 'nowrap',
                  transition: 'color 400ms',
                }}
              >
                {phase.label}
              </span>
            </div>

            {/* Connector line */}
            {i < PHASES.length - 1 && (
              <div
                style={{
                  flex: 1,
                  height: '1.5px',
                  marginBottom: '1.25rem', // align with circle centre
                  background: isDone ? 'var(--color-success)' : 'var(--color-border)',
                  transition: 'background 400ms',
                }}
              />
            )}
          </div>
        )
      })}
    </div>
  )
}

function ProgressBar({
  pct,
  failed,
  complete,
}: {
  pct: number
  failed: boolean
  complete: boolean
}) {
  const color = failed
    ? 'var(--color-danger)'
    : complete
    ? 'var(--color-success)'
    : 'var(--color-accent)'

  const glow = failed
    ? 'rgba(248,81,73,0.35)'
    : complete
    ? 'rgba(63,185,80,0.35)'
    : 'rgba(88,166,255,0.35)'

  return (
    <div>
      <div
        style={{
          height: '6px',
          background: 'var(--color-bg-elevated)',
          borderRadius: '999px',
          overflow: 'hidden',
        }}
      >
        <div
          style={{
            height: '100%',
            width: `${pct}%`,
            borderRadius: '999px',
            background: !failed && !complete
              ? `linear-gradient(90deg, ${color} 0%, var(--color-accent-hover) 50%, ${color} 100%)`
              : color,
            backgroundSize: !failed && !complete ? '200% 100%' : undefined,
            animation: !failed && !complete && pct < 100
              ? 'progress-shimmer 2.5s linear infinite'
              : undefined,
            boxShadow: `0 0 12px ${glow}`,
            transition: 'width 600ms ease, background 400ms',
          }}
        />
      </div>

      {/* Percentage label */}
      <div
        style={{
          display: 'flex',
          justifyContent: 'flex-end',
          marginTop: '0.375rem',
          fontSize: '0.75rem',
          fontFamily: 'var(--font-mono)',
          color: 'var(--color-text-muted)',
        }}
      >
        {pct}%
      </div>
    </div>
  )
}

function EntityCounts({ counts }: { counts: Record<string, number> }) {
  const items = [
    { key: 'characters',    label: 'Characters',    color: 'var(--color-node-character)'    },
    { key: 'locations',     label: 'Locations',     color: 'var(--color-node-location)'     },
    { key: 'events',        label: 'Events',        color: 'var(--color-node-event)'        },
    { key: 'relationships', label: 'Relationships', color: 'var(--color-node-relationship)' },
  ]

  const visible = items.filter((item) => (counts[item.key] ?? 0) > 0)
  if (visible.length === 0) return null

  return (
    <div style={{ display: 'flex', gap: '1rem', flexWrap: 'wrap' }}>
      {visible.map(({ key, label, color }) => (
        <div
          key={key}
          style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '0.125rem' }}
        >
          <span
            style={{
              fontFamily: 'var(--font-mono)',
              fontSize: '1.125rem',
              fontWeight: 700,
              color,
              animation: 'count-in 300ms ease both',
            }}
          >
            {(counts[key] ?? 0).toLocaleString()}
          </span>
          <span style={{ fontSize: '0.6875rem', color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.06em' }}>
            {label}
          </span>
        </div>
      ))}
    </div>
  )
}

function WsIndicator({ connected }: { connected: boolean }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: '0.375rem' }}>
      <div
        style={{
          width: '6px',
          height: '6px',
          borderRadius: '50%',
          background: connected ? 'var(--color-success)' : 'var(--color-text-muted)',
          animation: connected ? 'pulse-ring 2s ease-out infinite' : undefined,
        }}
      />
      <span style={{ fontSize: '0.6875rem', color: 'var(--color-text-muted)', fontFamily: 'var(--font-mono)' }}>
        {connected ? 'live' : 'polling'}
      </span>
    </div>
  )
}
