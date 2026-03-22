/**
 * NovelList — previously processed novels library.
 *
 * Each card shows: title, status badge, entity counts (when complete),
 * and contextual actions (Open / View Progress / Delete).
 *
 * Stores: (none — data passed from UploadPage, delete via useDeleteNovel)
 * Hooks:  useDeleteNovel
 *
 * Props:
 *   novels             — list of NovelSummary objects
 *   onOpen(novelId)    — navigate to explore view
 *   onProcess(novelId) — navigate to processing view
 */

import { useState } from 'react'
import { useDeleteNovel } from '@/hooks'
import type { NovelSummary, ProcessingStatus } from '@/types/api'

// ── Status badge ──────────────────────────────────────────────────────────────

const STATUS_CONFIG: Record<
  ProcessingStatus,
  { label: string; color: string; bg: string; pulse: boolean }
> = {
  pending: {
    label: 'Pending',
    color: 'var(--color-text-muted)',
    bg: 'var(--color-bg-elevated)',
    pulse: false,
  },
  chunking: {
    label: 'Parsing',
    color: 'var(--color-accent)',
    bg: 'var(--color-accent-muted)',
    pulse: true,
  },
  extracting: {
    label: 'Extracting',
    color: 'var(--color-accent)',
    bg: 'var(--color-accent-muted)',
    pulse: true,
  },
  building_graph: {
    label: 'Building Graph',
    color: 'var(--color-accent)',
    bg: 'var(--color-accent-muted)',
    pulse: true,
  },
  complete: {
    label: 'Complete',
    color: 'var(--color-success)',
    bg: 'rgba(63,185,80,0.12)',
    pulse: false,
  },
  failed: {
    label: 'Failed',
    color: 'var(--color-danger)',
    bg: 'rgba(248,81,73,0.12)',
    pulse: false,
  },
}

function StatusBadge({ status }: { status: ProcessingStatus }) {
  const cfg = STATUS_CONFIG[status] ?? STATUS_CONFIG.pending
  return (
    <span
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: '0.375rem',
        padding: '0.1875rem 0.625rem',
        borderRadius: '999px',
        fontSize: '0.75rem',
        fontWeight: 500,
        color: cfg.color,
        background: cfg.bg,
      }}
    >
      {cfg.pulse && (
        <span
          style={{
            width: '6px',
            height: '6px',
            borderRadius: '50%',
            background: cfg.color,
            display: 'inline-block',
            animation: 'pulse-ring 1.4s ease-out infinite',
          }}
        />
      )}
      {cfg.label}
    </span>
  )
}

// ── Novel card ────────────────────────────────────────────────────────────────

interface CardProps {
  novel: NovelSummary
  onOpen: () => void
  onProcess: () => void
  onDelete: () => void
  deleting: boolean
}

function NovelCard({ novel, onOpen, onProcess, onDelete, deleting }: CardProps) {
  const [confirmDelete, setConfirmDelete] = useState(false)

  const isActive =
    novel.status === 'chunking' ||
    novel.status === 'extracting' ||
    novel.status === 'building_graph'

  return (
    <div
      style={{
        display: 'flex',
        alignItems: 'center',
        gap: '1rem',
        padding: '0.875rem 1.25rem',
        background: 'var(--color-bg-surface)',
        border: '1px solid var(--color-border)',
        borderRadius: '0.625rem',
        transition: 'border-color 150ms',
      }}
      onMouseEnter={(e) =>
        ((e.currentTarget as HTMLDivElement).style.borderColor = 'var(--color-border-subtle)')
      }
      onMouseLeave={(e) =>
        ((e.currentTarget as HTMLDivElement).style.borderColor = 'var(--color-border)')
      }
    >
      {/* Title + meta */}
      <div style={{ flex: 1, minWidth: 0 }}>
        <div
          style={{
            fontSize: '0.9375rem',
            fontWeight: 500,
            color: 'var(--color-text-primary)',
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
          }}
        >
          {novel.title ?? <span style={{ color: 'var(--color-text-muted)' }}>Untitled</span>}
        </div>
        {novel.status === 'complete' && (novel.node_count > 0 || novel.edge_count > 0) && (
          <div
            style={{
              marginTop: '0.25rem',
              fontSize: '0.75rem',
              color: 'var(--color-text-muted)',
              fontFamily: 'var(--font-mono)',
            }}
          >
            {novel.node_count} nodes · {novel.edge_count} edges
          </div>
        )}
      </div>

      {/* Status badge */}
      <StatusBadge status={novel.status} />

      {/* Actions */}
      <div style={{ display: 'flex', gap: '0.5rem', flexShrink: 0 }}>
        {novel.status === 'complete' && (
          <ActionButton onClick={onOpen} primary>
            Open →
          </ActionButton>
        )}
        {isActive && (
          <ActionButton onClick={onProcess}>View progress</ActionButton>
        )}
        {novel.status === 'failed' && (
          <ActionButton onClick={onProcess}>Retry</ActionButton>
        )}

        {/* Delete */}
        {confirmDelete ? (
          <>
            <ActionButton
              onClick={() => { setConfirmDelete(false); onDelete() }}
              danger
              disabled={deleting}
            >
              {deleting ? '…' : 'Confirm'}
            </ActionButton>
            <ActionButton onClick={() => setConfirmDelete(false)}>
              Cancel
            </ActionButton>
          </>
        ) : (
          <ActionButton onClick={() => setConfirmDelete(true)}>Delete</ActionButton>
        )}
      </div>
    </div>
  )
}

// ── Tiny button helper ────────────────────────────────────────────────────────

function ActionButton({
  children,
  onClick,
  primary,
  danger,
  disabled,
}: {
  children: React.ReactNode
  onClick: () => void
  primary?: boolean
  danger?: boolean
  disabled?: boolean
}) {
  const base: React.CSSProperties = {
    padding: '0.3125rem 0.75rem',
    borderRadius: '0.375rem',
    fontSize: '0.8125rem',
    fontWeight: 500,
    cursor: disabled ? 'not-allowed' : 'pointer',
    transition: 'background 120ms, color 120ms',
    border: '1px solid transparent',
  }

  const variant: React.CSSProperties = primary
    ? {
        background: 'var(--color-accent)',
        color: '#fff',
        borderColor: 'var(--color-accent)',
      }
    : danger
    ? {
        background: 'rgba(248,81,73,0.12)',
        color: 'var(--color-danger)',
        borderColor: 'rgba(248,81,73,0.3)',
      }
    : {
        background: 'transparent',
        color: 'var(--color-text-secondary)',
        borderColor: 'var(--color-border)',
      }

  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      style={{ ...base, ...variant }}
      onMouseEnter={(e) => {
        if (disabled) return
        const btn = e.target as HTMLButtonElement
        if (primary) {
          btn.style.background = 'var(--color-accent-hover)'
        } else if (danger) {
          btn.style.background = 'rgba(248,81,73,0.2)'
        } else {
          btn.style.borderColor = 'var(--color-accent)'
          btn.style.color = 'var(--color-accent)'
        }
      }}
      onMouseLeave={(e) => {
        const btn = e.target as HTMLButtonElement
        if (primary) btn.style.background = 'var(--color-accent)'
        else if (danger) btn.style.background = 'rgba(248,81,73,0.12)'
        else {
          btn.style.borderColor = 'var(--color-border)'
          btn.style.color = 'var(--color-text-secondary)'
        }
      }}
    >
      {children}
    </button>
  )
}

// ── Main component ────────────────────────────────────────────────────────────

interface NovelListProps {
  novels: NovelSummary[]
  onOpen: (novelId: string) => void
  onProcess: (novelId: string) => void
}

export default function NovelList({ novels, onOpen, onProcess }: NovelListProps) {
  const { mutate: deleteNovel, variables: deletingId } = useDeleteNovel()

  const sorted = [...novels].sort((a, b) => {
    // Complete first, then by title
    if (a.status === 'complete' && b.status !== 'complete') return -1
    if (b.status === 'complete' && a.status !== 'complete') return 1
    return (a.title ?? '').localeCompare(b.title ?? '')
  })

  return (
    <div>
      <h2
        style={{
          fontSize: '0.8125rem',
          fontWeight: 600,
          color: 'var(--color-text-muted)',
          textTransform: 'uppercase',
          letterSpacing: '0.08em',
          marginBottom: '0.75rem',
        }}
      >
        Previously processed
      </h2>
      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
        {sorted.map((novel) => (
          <NovelCard
            key={novel.novel_id}
            novel={novel}
            onOpen={() => onOpen(novel.novel_id)}
            onProcess={() => onProcess(novel.novel_id)}
            onDelete={() => deleteNovel(novel.novel_id)}
            deleting={deletingId === novel.novel_id}
          />
        ))}
      </div>
    </div>
  )
}
