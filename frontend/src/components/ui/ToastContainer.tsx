/**
 * ToastContainer
 *
 * Renders all active toasts from toastStore in the bottom-right corner.
 * Each toast auto-dismisses after its `duration` (unless duration === 0).
 * Error toasts remain until the user explicitly dismisses them.
 */

import { useEffect } from 'react'
import { useToastStore } from '@/stores/toastStore'
import type { Toast } from '@/stores/toastStore'

// ── Single toast item ─────────────────────────────────────────────────────────

const SEVERITY_STYLES: Record<Toast['severity'], { border: string; icon: string; iconColor: string }> = {
  info:    { border: 'var(--color-border-subtle)', icon: 'ℹ',  iconColor: 'var(--color-text-muted)' },
  success: { border: '#3a6644',                   icon: '✓',  iconColor: '#6bbf7f' },
  warning: { border: '#6b5400',                   icon: '⚠',  iconColor: '#dfaa3e' },
  error:   { border: '#6b2222',                   icon: '✕',  iconColor: '#d07070' },
}

function ToastItem({ toast }: { toast: Toast }) {
  const dismiss = useToastStore((s) => s.dismiss)
  const { border, icon, iconColor } = SEVERITY_STYLES[toast.severity]

  useEffect(() => {
    if (!toast.duration) return
    const id = setTimeout(() => dismiss(toast.id), toast.duration)
    return () => clearTimeout(id)
  }, [toast.id, toast.duration, dismiss])

  return (
    <div
      role="alert"
      style={{
        display: 'flex',
        alignItems: 'flex-start',
        gap: '0.625rem',
        padding: '0.75rem 1rem',
        background: 'var(--color-bg-elevated)',
        border: `1px solid ${border}`,
        borderRadius: '6px',
        boxShadow: '0 4px 16px rgba(0,0,0,0.4)',
        maxWidth: '22rem',
        animation: 'toast-enter 200ms ease both',
        fontFamily: 'var(--font-sans)',
        fontSize: '0.8125rem',
      }}
    >
      {/* Icon */}
      <span
        aria-hidden
        style={{
          color: iconColor,
          fontSize: '0.875rem',
          lineHeight: 1.5,
          flexShrink: 0,
          fontWeight: 700,
        }}
      >
        {icon}
      </span>

      {/* Message + action */}
      <div style={{ flex: 1, minWidth: 0 }}>
        <p style={{
          margin: 0,
          color: 'var(--color-text-primary)',
          lineHeight: 1.5,
          wordBreak: 'break-word',
        }}>
          {toast.message}
        </p>

        {toast.action && (
          <button
            onClick={() => { toast.action!.onClick(); dismiss(toast.id) }}
            style={{
              marginTop: '0.375rem',
              padding: '0.2rem 0.6rem',
              background: 'transparent',
              border: `1px solid ${border}`,
              borderRadius: '4px',
              color: iconColor,
              fontSize: '0.75rem',
              cursor: 'pointer',
              fontFamily: 'var(--font-sans)',
            }}
          >
            {toast.action.label}
          </button>
        )}
      </div>

      {/* Dismiss button */}
      <button
        onClick={() => dismiss(toast.id)}
        aria-label="Dismiss"
        style={{
          background: 'transparent',
          border: 'none',
          color: 'var(--color-text-muted)',
          cursor: 'pointer',
          fontSize: '0.875rem',
          lineHeight: 1,
          padding: '2px 0 0 0',
          flexShrink: 0,
          opacity: 0.6,
        }}
      >
        ✕
      </button>
    </div>
  )
}

// ── Container ─────────────────────────────────────────────────────────────────

export default function ToastContainer() {
  const toasts = useToastStore((s) => s.toasts)

  if (toasts.length === 0) return null

  return (
    <div
      aria-live="polite"
      style={{
        position: 'fixed',
        bottom: '1.5rem',
        right: '1.5rem',
        zIndex: 9999,
        display: 'flex',
        flexDirection: 'column',
        gap: '0.5rem',
        pointerEvents: 'none',
      }}
    >
      {toasts.map((t) => (
        <div key={t.id} style={{ pointerEvents: 'auto' }}>
          <ToastItem toast={t} />
        </div>
      ))}
    </div>
  )
}
