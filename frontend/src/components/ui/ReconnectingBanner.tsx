/**
 * ReconnectingBanner
 *
 * Shown as a slim top bar while the WebSocket is attempting to reconnect.
 * Read wsReconnecting from novelStore.
 */

import { useNovelStore } from '@/stores/novelStore'

export default function ReconnectingBanner() {
  const reconnecting = useNovelStore((s) => s.wsReconnecting)

  if (!reconnecting) return null

  return (
    <div
      role="status"
      aria-live="polite"
      style={{
        position: 'fixed',
        top: 0,
        left: 0,
        right: 0,
        zIndex: 10000,
        background: 'rgba(200,146,42,0.15)',
        borderBottom: '1px solid rgba(200,146,42,0.3)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        gap: '0.5rem',
        padding: '0.375rem 1rem',
        fontSize: '0.75rem',
        fontFamily: 'var(--font-sans)',
        color: 'var(--color-accent-hover)',
        backdropFilter: 'blur(4px)',
      }}
    >
      {/* Spinner */}
      <svg
        width="12"
        height="12"
        viewBox="0 0 12 12"
        style={{ animation: 'spin 1s linear infinite', flexShrink: 0 }}
      >
        <circle cx="6" cy="6" r="4.5" fill="none" stroke="currentColor" strokeWidth="1.5" strokeDasharray="20" strokeDashoffset="6" />
      </svg>
      Reconnecting to live progress stream…
    </div>
  )
}
