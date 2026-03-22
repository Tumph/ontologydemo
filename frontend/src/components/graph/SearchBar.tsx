/**
 * SearchBar — floating entity-search with autocomplete.
 *
 * Filters all graph nodes by label. Shows top 8 matches in a dropdown
 * colour-coded by group. Keyboard-navigable (↑ ↓ Enter Escape).
 *
 * Props:
 *   nodes     — array of all nodes to search over
 *   onSelect  — called with nodeId when user picks a result
 */

import { useState, useRef, useMemo, type KeyboardEvent } from 'react'
import type { GraphNode } from '@/types/graph'
import { GROUP_COLORS } from './graphConstants'

interface SearchBarProps {
  nodes: GraphNode[]
  onSelect: (nodeId: string) => void
}

export default function SearchBar({ nodes, onSelect }: SearchBarProps) {
  const [query, setQuery] = useState('')
  const [open, setOpen]   = useState(false)
  const [hi, setHi]       = useState(0)
  const inputRef = useRef<HTMLInputElement>(null)

  const results = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return []
    return nodes
      .filter((n) => n.label.toLowerCase().includes(q))
      .sort((a, b) => {
        const al = a.label.toLowerCase()
        const bl = b.label.toLowerCase()
        // exact → starts-with → contains
        if (al === q && bl !== q) return -1
        if (bl === q && al !== q) return 1
        if (al.startsWith(q) && !bl.startsWith(q)) return -1
        if (bl.startsWith(q) && !al.startsWith(q)) return 1
        return al.localeCompare(bl)
      })
      .slice(0, 8)
  }, [nodes, query])

  const commit = (nodeId: string) => {
    setQuery('')
    setOpen(false)
    onSelect(nodeId)
  }

  const handleKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (!open || results.length === 0) return
    if (e.key === 'ArrowDown')  { e.preventDefault(); setHi((i) => Math.min(i + 1, results.length - 1)) }
    if (e.key === 'ArrowUp')    { e.preventDefault(); setHi((i) => Math.max(i - 1, 0)) }
    if (e.key === 'Enter')      { e.preventDefault(); commit(results[hi].id) }
    if (e.key === 'Escape')     { setOpen(false); setQuery('') }
  }

  return (
    <div style={{ position: 'relative', width: '13rem' }}>
      <input
        ref={inputRef}
        type="text"
        value={query}
        placeholder="Search entities…"
        onChange={(e) => { setQuery(e.target.value); setOpen(true); setHi(0) }}
        onFocus={() => query && setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 160)}
        onKeyDown={handleKey}
        style={{
          width: '100%',
          padding: '0.375rem 0.75rem',
          background: 'rgba(13,17,23,0.92)',
          backdropFilter: 'blur(6px)',
          border: '1px solid var(--color-border)',
          borderRadius: '0.375rem',
          color: 'var(--color-text-primary)',
          fontSize: '0.8125rem',
          fontFamily: 'var(--font-sans)',
          outline: 'none',
          boxSizing: 'border-box',
          transition: 'border-color 150ms',
        }}
        onFocusCapture={(e) => (e.target.style.borderColor = 'var(--color-accent)')}
        onBlurCapture={(e)  => (e.target.style.borderColor = 'var(--color-border)')}
      />

      {open && results.length > 0 && (
        <div
          style={{
            position: 'absolute',
            top: 'calc(100% + 4px)',
            left: 0,
            right: 0,
            background: 'var(--color-bg-elevated)',
            border: '1px solid var(--color-border)',
            borderRadius: '0.5rem',
            overflow: 'hidden',
            zIndex: 200,
            boxShadow: '0 8px 24px rgba(0,0,0,0.5)',
          }}
        >
          {results.map((node, i) => (
            <div
              key={node.id}
              onMouseDown={() => commit(node.id)}
              onMouseEnter={() => setHi(i)}
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: '0.5rem',
                padding: '0.4375rem 0.75rem',
                cursor: 'pointer',
                background: i === hi ? 'var(--color-bg-overlay)' : 'transparent',
                transition: 'background 80ms',
              }}
            >
              {/* Group colour dot */}
              <span
                style={{
                  width: '8px',
                  height: '8px',
                  borderRadius: '50%',
                  flexShrink: 0,
                  background: GROUP_COLORS[node.group] ?? '#8b949e',
                }}
              />
              {/* Label */}
              <span
                style={{
                  flex: 1,
                  color: 'var(--color-text-primary)',
                  fontSize: '0.8125rem',
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                }}
              >
                {node.label}
              </span>
              {/* Group tag */}
              <span
                style={{
                  fontSize: '0.6875rem',
                  color: 'var(--color-text-muted)',
                  flexShrink: 0,
                }}
              >
                {node.group}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
