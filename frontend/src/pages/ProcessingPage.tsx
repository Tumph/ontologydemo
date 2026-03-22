/**
 * ProcessingPage  /processing/:novelId
 *
 * Full-screen wrapper for ProgressTracker.
 * Navigates to the graph view on completion with a fade-scale-out transition.
 * Design: warm, anticipatory — each step named for what it's "reading".
 *
 * Stores:  novelStore (processingStatus)
 * Navigate: → /explore/:novelId/graph  on completion
 *           ← /upload                  via back link
 */

import { useState, useEffect } from 'react'
import { useParams, useNavigate, Link } from 'react-router-dom'
import { useNovelStore } from '@/stores'
import ProgressTracker from '@/components/processing/ProgressTracker'

export default function ProcessingPage() {
  const { novelId }       = useParams<{ novelId: string }>()
  const navigate          = useNavigate()
  const processingStatus  = useNovelStore((s) => s.processingStatus)
  const [exiting, setExiting] = useState(false)

  // Smooth exit: scale-fade → navigate
  useEffect(() => {
    if (processingStatus?.status === 'complete' && novelId && !exiting) {
      setExiting(true)
      const t = setTimeout(() => {
        navigate(`/explore/${novelId}/graph`, { replace: true })
      }, 700)
      return () => clearTimeout(t)
    }
  }, [processingStatus?.status, novelId, exiting, navigate])

  if (!novelId) {
    navigate('/upload', { replace: true })
    return null
  }

  return (
    <div
      style={{
        height: '100%',
        display: 'flex',
        flexDirection: 'column',
        background: 'var(--color-bg-base)',
        // Warm vignette from top
        backgroundImage: 'radial-gradient(ellipse 60% 30% at 50% 0%, rgba(200,146,42,0.06) 0%, transparent 70%)',
        opacity: exiting ? 0 : 1,
        transform: exiting ? 'scale(1.02)' : 'scale(1)',
        transition: exiting ? 'opacity 600ms ease, transform 600ms ease' : 'none',
        pointerEvents: exiting ? 'none' : undefined,
      }}
    >
      {/* ── Top bar ────────────────────────────────────────────────────────── */}
      <div style={{
        height: '3rem',
        display: 'flex',
        alignItems: 'center',
        padding: '0 1.5rem',
        borderBottom: '1px solid var(--color-border)',
        background: 'var(--color-bg-surface)',
        flexShrink: 0,
        gap: '0.75rem',
        boxShadow: 'inset 0 1px 0 rgba(200,146,42,0.08)',
      }}>
        {/* Wordmark */}
        <Link
          to="/upload"
          style={{
            fontFamily: 'var(--font-serif)',
            fontSize: '1rem',
            textDecoration: 'none',
            lineHeight: 1,
          }}
        >
          <span style={{ fontStyle: 'italic', fontWeight: 400, color: 'var(--color-text-muted)' }}>
            Narrative
          </span>
          <span style={{ fontStyle: 'normal', fontWeight: 700, color: 'var(--color-accent-hover)' }}>
            Graph
          </span>
        </Link>

        <span style={{ color: 'var(--color-border)', fontSize: '0.875rem' }}>/</span>
        <span style={{ color: 'var(--color-text-muted)', fontSize: '0.8125rem' }}>
          Processing
        </span>

        <div style={{ flex: 1 }} />

        <Link
          to="/upload"
          style={{
            fontSize: '0.8125rem',
            color: 'var(--color-text-muted)',
            textDecoration: 'none',
            transition: 'color 150ms',
          }}
          onMouseEnter={(e) => ((e.target as HTMLAnchorElement).style.color = 'var(--color-text-secondary)')}
          onMouseLeave={(e) => ((e.target as HTMLAnchorElement).style.color = 'var(--color-text-muted)')}
        >
          ← Back to library
        </Link>
      </div>

      {/* ── Main content ───────────────────────────────────────────────────── */}
      <div style={{
        flex: 1,
        overflowY: 'auto',
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        padding: '4rem 1.5rem',
        gap: '2rem',
      }}>
        {/* Header */}
        <div style={{ width: '100%', maxWidth: '52rem', textAlign: 'center' }}>
          {/* Constellation loader */}
          <div className="loading-constellation" style={{ marginBottom: '1.5rem' }} aria-hidden>
            <span /><span /><span /><span /><span />
          </div>

          <h1 style={{
            fontFamily: 'var(--font-serif)',
            fontStyle: 'italic',
            fontSize: 'clamp(1.25rem, 3vw, 1.75rem)',
            fontWeight: 400,
            color: 'var(--color-text-primary)',
            margin: '0 0 0.625rem',
            letterSpacing: '-0.01em',
          }}>
            Reading and comprehending…
          </h1>
          <p style={{
            margin: 0,
            color: 'var(--color-text-muted)',
            fontSize: '0.875rem',
            lineHeight: 1.65,
          }}>
            Extracting every character, place, event, and relationship — chapter by chapter.
          </p>
        </div>

        {/* Progress tracker */}
        <ProgressTracker novelId={novelId} />

        {/* Footer note */}
        <p style={{
          fontFamily: 'var(--font-serif)',
          fontStyle: 'italic',
          fontSize: '0.8125rem',
          color: 'var(--color-text-muted)',
          maxWidth: '28rem',
          textAlign: 'center',
          margin: 0,
          lineHeight: 1.7,
          opacity: 0.7,
        }}>
          Richer texts yield richer graphs. A full novel may take a minute or two.
        </p>
      </div>
    </div>
  )
}
