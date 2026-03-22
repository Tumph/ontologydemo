/**
 * UploadPage  /upload
 *
 * Landing page. Literary aesthetic — warm, inviting, serif hero text.
 * Renders DropZone (paste/upload form) and NovelList (prior novels).
 *
 * Stores:  novelStore (setNovels)
 * Hooks:   useNovels
 * Navigate: → /processing/:novelId  after upload
 *           → /explore/:novelId     when opening a completed novel
 */

import { useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { useNovels } from '@/hooks'
import { useNovelStore } from '@/stores'
import DropZone from '@/components/upload/DropZone'
import NovelList from '@/components/upload/NovelList'

export default function UploadPage() {
  const navigate = useNavigate()
  const { data: novelData } = useNovels()
  const setNovels = useNovelStore((s) => s.setNovels)

  useEffect(() => {
    if (novelData) setNovels(novelData)
  }, [novelData, setNovels])

  const novels = novelData ?? []

  return (
    <div
      style={{
        minHeight: '100%',
        display: 'flex',
        flexDirection: 'column',
        overflowY: 'auto',
        background: 'var(--color-bg-base)',
        // Warm amber radial glow from top-centre, like candlelight on a page
        backgroundImage: [
          'radial-gradient(ellipse 70% 35% at 50% 0%, rgba(200,146,42,0.07) 0%, transparent 70%)',
          'radial-gradient(ellipse 40% 20% at 50% 0%, rgba(200,146,42,0.04) 0%, transparent 60%)',
        ].join(', '),
      }}
    >
      {/* ── Minimal header ─────────────────────────────────────────────────── */}
      <header style={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        padding: '1.25rem 2rem',
        flexShrink: 0,
      }}>
        <span
          style={{
            fontFamily: 'var(--font-serif)',
            fontSize: '1.0625rem',
            lineHeight: 1,
          }}
        >
          <span style={{ fontStyle: 'italic', fontWeight: 400, color: 'var(--color-text-muted)' }}>
            Narrative
          </span>
          <span style={{ fontStyle: 'normal', fontWeight: 700, color: 'var(--color-accent-hover)' }}>
            Graph
          </span>
        </span>

        {novels.length > 0 && (
          <span style={{ fontSize: '0.75rem', color: 'var(--color-text-muted)' }}>
            {novels.length} novel{novels.length !== 1 ? 's' : ''} in library
          </span>
        )}
      </header>

      {/* ── Hero ───────────────────────────────────────────────────────────── */}
      <div style={{
        flex: 1,
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        padding: '3rem 1.5rem 5rem',
        gap: '3rem',
      }}>
        <div style={{ textAlign: 'center', maxWidth: '36rem' }}>
          {/* Decorative rule above heading */}
          <div style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            gap: '0.75rem',
            marginBottom: '1.5rem',
          }}>
            <div style={{ height: '1px', width: '3rem', background: 'var(--color-accent-muted)' }} />
            <svg width="10" height="10" viewBox="0 0 10 10" fill="var(--color-accent)" opacity="0.5">
              <polygon points="5,0 10,5 5,10 0,5" />
            </svg>
            <div style={{ height: '1px', width: '3rem', background: 'var(--color-accent-muted)' }} />
          </div>

          <h1 style={{
            fontFamily: 'var(--font-serif)',
            fontSize: 'clamp(1.875rem, 4.5vw, 2.75rem)',
            fontWeight: 700,
            lineHeight: 1.2,
            letterSpacing: '-0.01em',
            color: 'var(--color-text-primary)',
            margin: '0 0 1.25rem',
          }}>
            Every story is a{' '}
            <em style={{
              fontStyle: 'italic',
              fontWeight: 400,
              color: 'var(--color-accent-hover)',
            }}>
              constellation
            </em>{' '}
            waiting to be charted.
          </h1>

          <p style={{
            color: 'var(--color-text-muted)',
            fontSize: '0.9375rem',
            lineHeight: 1.75,
            margin: 0,
            fontFamily: 'var(--font-sans)',
          }}>
            Paste any novel in plain text. NarrativeGraph reads it as a scholar would —
            drawing out every character, place, event, and relationship — then builds an
            interactive map you can explore, filter, and query with SPARQL.
          </p>
        </div>

        {/* ── Upload form ─────────────────────────────────────────────────── */}
        <DropZone onUploaded={(novelId) => navigate(`/processing/${novelId}`)} />

        {/* ── Divider ─────────────────────────────────────────────────────── */}
        <div style={{
          display: 'flex',
          alignItems: 'center',
          gap: '1rem',
          width: '100%',
          maxWidth: '52rem',
          color: 'var(--color-text-muted)',
          fontSize: '0.75rem',
        }}>
          <div style={{ flex: 1, height: '1px', background: 'var(--color-border-subtle)' }} />
          <span style={{ fontFamily: 'var(--font-serif)', fontStyle: 'italic', opacity: 0.7 }}>
            the richer the text, the deeper the map
          </span>
          <div style={{ flex: 1, height: '1px', background: 'var(--color-border-subtle)' }} />
        </div>

        {/* ── Previously processed novels ─────────────────────────────────── */}
        {novels.length > 0 && (
          <div style={{ width: '100%', maxWidth: '52rem' }}>
            <NovelList
              novels={novels}
              onOpen={(novelId) => navigate(`/explore/${novelId}/graph`)}
              onProcess={(novelId) => navigate(`/processing/${novelId}`)}
            />
          </div>
        )}

        {/* ── Empty state ──────────────────────────────────────────────────── */}
        {novels.length === 0 && (
          <div style={{ textAlign: 'center', maxWidth: '28rem' }}>
            <p style={{
              fontFamily: 'var(--font-serif)',
              fontStyle: 'italic',
              color: 'var(--color-text-muted)',
              fontSize: '0.875rem',
              lineHeight: 1.7,
              margin: 0,
            }}>
              No novels yet. Try pasting the opening chapter of any book above —
              even a few pages will reveal a first constellation of characters and events.
            </p>
          </div>
        )}
      </div>
    </div>
  )
}
