/**
 * DropZone — primary upload form on the landing page.
 *
 * Large textarea for pasting a novel, title + author inputs, and a
 * "Process Novel" button.  Also acts as a drag-and-drop target: dropping a
 * .txt file populates the textarea so the user can review before submitting.
 *
 * Stores: (none — result returned via onUploaded callback)
 * Hooks:  useUploadNovel
 *
 * Props:
 *   onUploaded(novelId) — called immediately after a successful upload
 */

import { useState, useRef, useCallback, type DragEvent, type ChangeEvent } from 'react'
import { useUploadNovel } from '@/hooks'

interface DropZoneProps {
  onUploaded: (novelId: string) => void
}

// ── Helpers ───────────────────────────────────────────────────────────────────

function wordCount(text: string) {
  const trimmed = text.trim()
  return trimmed ? trimmed.split(/\s+/).length : 0
}

function formatCount(n: number) {
  return n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n)
}

// ── Component ─────────────────────────────────────────────────────────────────

export default function DropZone({ onUploaded }: DropZoneProps) {
  const [title, setTitle] = useState('')
  const [text, setText] = useState('')
  const [isDragging, setIsDragging] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const textareaRef = useRef<HTMLTextAreaElement>(null)

  const { mutate: upload, isPending } = useUploadNovel()

  // ── File reading ────────────────────────────────────────────────────────────

  const readFile = useCallback(
    (file: File) => {
      if (!file.name.endsWith('.txt') && !file.type.startsWith('text/')) {
        setError('Only plain-text (.txt) files are supported.')
        return
      }
      if (file.size > 50 * 1024 * 1024) {
        setError('File exceeds the 50 MB limit.')
        return
      }
      const reader = new FileReader()
      reader.onload = (e) => {
        const content = (e.target?.result as string) ?? ''
        setText(content)
        if (!title && file.name) {
          setTitle(
            file.name
              .replace(/\.txt$/i, '')
              .replace(/[-_]/g, ' ')
              .replace(/\b\w/g, (c) => c.toUpperCase()),
          )
        }
        setError(null)
        textareaRef.current?.focus()
      }
      reader.readAsText(file)
    },
    [title],
  )

  // ── Drag-and-drop handlers ──────────────────────────────────────────────────

  const onDragOver = (e: DragEvent) => { e.preventDefault(); setIsDragging(true) }
  const onDragLeave = (e: DragEvent) => {
    // Only clear when leaving the outermost element
    if (!e.currentTarget.contains(e.relatedTarget as Node)) setIsDragging(false)
  }
  const onDrop = (e: DragEvent) => {
    e.preventDefault()
    setIsDragging(false)
    const file = e.dataTransfer.files[0]
    if (file) readFile(file)
  }
  const onFileInput = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (file) readFile(file)
    // Reset so the same file can be re-selected
    e.target.value = ''
  }

  // ── Submit ──────────────────────────────────────────────────────────────────

  const handleSubmit = () => {
    const trimmed = text.trim()
    if (!trimmed) {
      setError('Paste your novel text or drop a .txt file first.')
      return
    }
    if (trimmed.length < 500) {
      setError('Text is too short — paste at least a page of content.')
      return
    }
    setError(null)
    const file = new File([trimmed], `${title.trim() || 'novel'}.txt`, {
      type: 'text/plain',
    })
    upload(
      { file, title: title.trim() || undefined },
      {
        onSuccess: (data) => onUploaded(data.novel_id),
        onError: (err) =>
          setError(err instanceof Error ? err.message : 'Upload failed. Please try again.'),
      },
    )
  }

  // ── Derived ─────────────────────────────────────────────────────────────────

  const words = wordCount(text)
  const chars = text.length
  const canSubmit = !isPending && text.trim().length >= 500

  // ── Render ──────────────────────────────────────────────────────────────────

  return (
    <div
      onDragOver={onDragOver}
      onDragLeave={onDragLeave}
      onDrop={onDrop}
      style={{
        width: '100%',
        maxWidth: '52rem',
        display: 'flex',
        flexDirection: 'column',
        gap: '0.875rem',
        position: 'relative',
      }}
    >
      {/* Drag overlay */}
      {isDragging && (
        <div
          style={{
            position: 'absolute',
            inset: 0,
            zIndex: 30,
            borderRadius: '0.875rem',
            border: '2px dashed var(--color-accent)',
            background: 'rgba(88, 166, 255, 0.06)',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            gap: '0.5rem',
            pointerEvents: 'none',
          }}
        >
          <span style={{ fontSize: '2rem' }}>📄</span>
          <span
            style={{
              color: 'var(--color-accent)',
              fontSize: '0.9375rem',
              fontWeight: 500,
            }}
          >
            Drop to load text
          </span>
        </div>
      )}

      {/* Title row */}
      <div style={{ display: 'flex', gap: '0.625rem' }}>
        <input
          type="text"
          placeholder="Title  (optional)"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          style={{
            flex: 1,
            padding: '0.625rem 1rem',
            background: 'var(--color-bg-surface)',
            border: '1px solid var(--color-border)',
            borderRadius: '0.5rem',
            color: 'var(--color-text-primary)',
            fontSize: '0.9375rem',
            fontFamily: 'var(--font-sans)',
            outline: 'none',
            transition: 'border-color 150ms',
          }}
          onFocus={(e) => (e.target.style.borderColor = 'var(--color-accent)')}
          onBlur={(e) => (e.target.style.borderColor = 'var(--color-border)')}
        />

        {/* Hidden file input */}
        <input
          ref={fileInputRef}
          type="file"
          accept=".txt,text/plain"
          onChange={onFileInput}
          style={{ display: 'none' }}
        />
        <button
          type="button"
          onClick={() => fileInputRef.current?.click()}
          style={{
            padding: '0.625rem 0.875rem',
            background: 'transparent',
            border: '1px solid var(--color-border)',
            borderRadius: '0.5rem',
            color: 'var(--color-text-secondary)',
            cursor: 'pointer',
            fontSize: '0.8125rem',
            whiteSpace: 'nowrap',
            transition: 'border-color 150ms, color 150ms',
          }}
          onMouseEnter={(e) => {
            ;(e.target as HTMLButtonElement).style.borderColor = 'var(--color-accent)'
            ;(e.target as HTMLButtonElement).style.color = 'var(--color-accent)'
          }}
          onMouseLeave={(e) => {
            ;(e.target as HTMLButtonElement).style.borderColor = 'var(--color-border)'
            ;(e.target as HTMLButtonElement).style.color = 'var(--color-text-secondary)'
          }}
        >
          Browse .txt
        </button>

        {/* Process Novel button — in the title row so it's immediately visible */}
        <button
          type="button"
          onClick={handleSubmit}
          disabled={!canSubmit}
          style={{
            padding: '0.625rem 1.25rem',
            background: canSubmit ? 'var(--color-accent)' : 'var(--color-bg-elevated)',
            border: 'none',
            borderRadius: '0.5rem',
            color: canSubmit ? '#fff' : 'var(--color-text-muted)',
            fontSize: '0.9375rem',
            fontWeight: 600,
            cursor: canSubmit ? 'pointer' : 'not-allowed',
            whiteSpace: 'nowrap',
            letterSpacing: '0.01em',
            transition: 'background 150ms, color 150ms, transform 80ms, box-shadow 150ms',
            boxShadow: canSubmit ? '0 0 16px rgba(88,166,255,0.25)' : 'none',
          }}
          onMouseEnter={(e) => {
            if (!canSubmit) return
            const btn = e.target as HTMLButtonElement
            btn.style.background = 'var(--color-accent-hover)'
            btn.style.boxShadow = '0 0 24px rgba(88,166,255,0.4)'
            btn.style.transform = 'translateY(-1px)'
          }}
          onMouseLeave={(e) => {
            if (!canSubmit) return
            const btn = e.target as HTMLButtonElement
            btn.style.background = 'var(--color-accent)'
            btn.style.boxShadow = '0 0 16px rgba(88,166,255,0.25)'
            btn.style.transform = 'translateY(0)'
          }}
          onMouseDown={(e) => {
            if (!canSubmit) return
            ;(e.target as HTMLButtonElement).style.transform = 'translateY(0)'
          }}
        >
          {isPending ? 'Uploading…' : 'Process Novel →'}
        </button>
      </div>

      {/* Main textarea */}
      <div style={{ position: 'relative' }}>
        <textarea
          ref={textareaRef}
          value={text}
          onChange={(e) => {
            setText(e.target.value)
            if (error) setError(null)
          }}
          placeholder={
            'Paste your novel here — or drag and drop a .txt file anywhere on this form.\n\n' +
            'NarrativeGraph will read the text, extract every character, location, event,\n' +
            'and relationship it can find, then build an interactive knowledge graph\n' +
            'you can explore in 2D or 3D, filter by chapter, and query with SPARQL.'
          }
          rows={14}
          style={{
            width: '100%',
            resize: 'vertical',
            minHeight: '16rem',
            padding: '1.25rem 1.25rem 2rem',
            background: 'var(--color-bg-surface)',
            border: `1px solid ${
              error
                ? 'var(--color-danger)'
                : isDragging
                ? 'var(--color-accent)'
                : 'var(--color-border)'
            }`,
            borderRadius: '0.875rem',
            color: 'var(--color-text-primary)',
            fontSize: '0.9375rem',
            fontFamily: 'var(--font-sans)',
            lineHeight: '1.75',
            outline: 'none',
            boxSizing: 'border-box',
            transition: 'border-color 150ms',
          }}
          onFocus={(e) => {
            if (!error) e.target.style.borderColor = 'var(--color-accent)'
          }}
          onBlur={(e) => {
            if (!error) e.target.style.borderColor = 'var(--color-border)'
          }}
        />

        {/* Word / char count */}
        {chars > 0 && (
          <div
            style={{
              position: 'absolute',
              bottom: '0.75rem',
              right: '1rem',
              fontSize: '0.75rem',
              color: 'var(--color-text-muted)',
              pointerEvents: 'none',
              fontFamily: 'var(--font-mono)',
            }}
          >
            {formatCount(words)} words · {formatCount(chars)} chars
          </div>
        )}
      </div>

      {/* Error message */}
      {error && (
        <p
          style={{
            margin: 0,
            color: 'var(--color-danger)',
            fontSize: '0.8125rem',
          }}
        >
          {error}
        </p>
      )}

      {/* Uploading status */}
      {isPending && (
        <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
          <span style={{ fontSize: '0.8125rem', color: 'var(--color-text-muted)' }}>
            Uploading…
          </span>
        </div>
      )}
    </div>
  )
}
