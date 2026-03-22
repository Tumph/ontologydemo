/**
 * QueryEditor
 *
 * Monospace textarea with CSS-based SPARQL syntax highlighting (pre overlay).
 * A read-only prefix header lists all auto-included namespace declarations.
 * Toolbar: [Run Query ▶] [Clear] [Copy]  — Ctrl/⌘+Enter also runs the query.
 * Tab key inserts 2 spaces for indentation.
 *
 * Stores: sparqlStore (currentQuery, setCurrentQuery, isLoading, error,
 *                      setLoading, setError, setResult, clearResult, pushHistory)
 * Hooks:  useSparqlQuery, useSparqlPrefixes
 *
 * Props:
 *   novelId — scope for the query (passed to SparqlQueryRequest.novel_id)
 */

import { useRef, useCallback, useMemo } from 'react'
import { useSparqlStore }              from '@/stores'
import { useSparqlQuery, useSparqlPrefixes } from '@/hooks'

// ── SPARQL tokenizer / highlighter ────────────────────────────────────────────

const SPARQL_KW = new Set([
  'SELECT', 'DISTINCT', 'REDUCED', 'CONSTRUCT', 'DESCRIBE', 'ASK',
  'PREFIX', 'BASE', 'FROM', 'NAMED', 'WHERE', 'FILTER', 'OPTIONAL',
  'UNION', 'MINUS', 'GRAPH', 'SERVICE', 'BIND', 'VALUES', 'HAVING',
  'LIMIT', 'OFFSET', 'EXISTS', 'NOT', 'IN', 'AS', 'ASC', 'DESC',
  'BY', 'GROUP', 'ORDER', 'STR', 'UCASE', 'LCASE', 'CONCAT', 'STRLEN',
  'CONTAINS', 'STRSTARTS', 'STRENDS', 'SUBSTR', 'REPLACE', 'REGEX',
  'DATATYPE', 'LANG', 'LANGMATCHES', 'IRI', 'URI', 'BNODE', 'RAND',
  'ABS', 'CEIL', 'FLOOR', 'ROUND', 'NOW', 'YEAR', 'MONTH', 'DAY',
  'HOURS', 'MINUTES', 'SECONDS', 'COALESCE', 'IF', 'ISIRI', 'ISURI',
  'ISLITERAL', 'ISNUMERIC', 'ISBLANK', 'BOUND', 'COUNT', 'SUM',
  'MIN', 'MAX', 'AVG', 'SAMPLE', 'TRUE', 'FALSE', 'UNDEF',
  'INSERT', 'DELETE', 'CLEAR', 'DROP', 'CREATE', 'LOAD', 'COPY', 'MOVE',
  'ADD', 'WITH', 'USING', 'SILENT', 'ALL',
])

function esc(s: string): string {
  return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
}

function highlightSparql(raw: string): string {
  const out: string[] = []
  let i = 0
  const N = raw.length

  while (i < N) {
    const ch = raw[i]

    // Comment
    if (ch === '#') {
      let j = i
      while (j < N && raw[j] !== '\n') j++
      out.push(`<span class="sp-c">${esc(raw.slice(i, j))}</span>`)
      i = j
      continue
    }

    // Newline
    if (ch === '\n') {
      out.push('\n')
      i++
      continue
    }

    // URI  <...>
    if (ch === '<') {
      let j = i + 1
      while (j < N && raw[j] !== '>' && raw[j] !== '\n' && raw[j] !== ' ') j++
      if (j < N && raw[j] === '>') {
        out.push(`<span class="sp-u">${esc(raw.slice(i, j + 1))}</span>`)
        i = j + 1
        continue
      }
    }

    // Variable  ?name
    if (ch === '?' && i + 1 < N && /[a-zA-Z_]/.test(raw[i + 1])) {
      let j = i + 1
      while (j < N && /\w/.test(raw[j])) j++
      out.push(`<span class="sp-v">${esc(raw.slice(i, j))}</span>`)
      i = j
      continue
    }

    // String literal  " or '
    if (ch === '"' || ch === "'") {
      let j = i + 1
      while (j < N && raw[j] !== ch && raw[j] !== '\n') {
        if (raw[j] === '\\') j++
        j++
      }
      if (j < N && raw[j] === ch) j++
      out.push(`<span class="sp-s">${esc(raw.slice(i, j))}</span>`)
      i = j
      continue
    }

    // Word: keyword, prefixed name, or plain identifier
    if (/[a-zA-Z_]/.test(ch)) {
      let j = i
      while (j < N && /[\w-]/.test(raw[j])) j++
      const word = raw.slice(i, j)

      // Prefixed name  word:local
      if (j < N && raw[j] === ':' && j + 1 < N && /[a-zA-Z_]/.test(raw[j + 1])) {
        let k = j + 1
        while (k < N && /\w/.test(raw[k])) k++
        out.push(`<span class="sp-p">${esc(raw.slice(i, k))}</span>`)
        i = k
        continue
      }

      if (SPARQL_KW.has(word.toUpperCase())) {
        out.push(`<span class="sp-k">${esc(word)}</span>`)
      } else {
        out.push(esc(word))
      }
      i = j
      continue
    }

    out.push(esc(ch))
    i++
  }

  return out.join('')
}

// Inject highlight CSS once via a <style> tag inside the component
const HL_CSS = `
  .sp-k { color: #79c0ff; font-weight: 600; }
  .sp-u { color: #7ee787; }
  .sp-v { color: #c084fc; }
  .sp-p { color: #7dd3fc; }
  .sp-s { color: #fbbf24; }
  .sp-c { color: #6e7681; font-style: italic; }
  @keyframes sp-spin { to { transform: rotate(360deg); } }
`

// ── Shared textarea / pre styles ──────────────────────────────────────────────

const MONO: React.CSSProperties = {
  fontFamily: '"SF Mono", ui-monospace, "Cascadia Code", "Fira Code", monospace',
  fontSize: '0.8125rem',
  lineHeight: 1.65,
  padding: '0.75rem',
  margin: 0,
  boxSizing: 'border-box',
  whiteSpace: 'pre-wrap',
  overflowWrap: 'break-word',
  wordBreak: 'break-all',
  tabSize: 2,
}

// ── SPARQL error formatter ────────────────────────────────────────────────────

/** Parse a raw API error message and return a human-readable SPARQL error string. */
function _formatSparqlError(err: unknown): string {
  const raw = err instanceof Error ? err.message : String(err)

  // Common patterns from rdflib / RDFLib / Blazegraph / Jena
  const lineColMatch = raw.match(/line\s+(\d+)[,:]?\s*(?:col(?:umn)?\s+)?(\d+)/i)
  const lineMatch    = raw.match(/line\s+(\d+)/i)
  const expectedMatch = raw.match(/expected\s+(.+?)(?:\.|$)/i)
  const unexpectedMatch = raw.match(/unexpected\s+token\s+['"«]?(.+?)['"»]?(?:\s|$)/i)

  const parts: string[] = []

  if (lineColMatch) {
    parts.push(`Syntax error at line ${lineColMatch[1]}, column ${lineColMatch[2]}.`)
  } else if (lineMatch) {
    parts.push(`Syntax error at line ${lineMatch[1]}.`)
  }

  if (unexpectedMatch) {
    parts.push(`Unexpected token: ${unexpectedMatch[1]}.`)
  }

  if (expectedMatch) {
    parts.push(`Expected: ${expectedMatch[1]}.`)
  }

  if (raw.toLowerCase().includes('parse') || raw.toLowerCase().includes('syntax')) {
    if (parts.length === 0) parts.push('SPARQL syntax error.')
    parts.push('Check for missing brackets, unclosed strings, or unknown prefixes.')
  }

  if (raw.toLowerCase().includes('unknown prefix') || raw.toLowerCase().includes('undefined prefix')) {
    parts.push('Tip: All common narr: prefixes are auto-included — check the header above.')
  }

  if (raw.toLowerCase().includes('timeout')) {
    return 'Query timed out. Try adding a LIMIT clause to reduce result size.'
  }

  if (raw.toLowerCase().includes('network') || raw.toLowerCase().includes('failed to fetch')) {
    return 'Network error — could not reach the server. Check your connection and try again.'
  }

  return parts.length > 0 ? parts.join(' ') : raw
}

// ── Main component ────────────────────────────────────────────────────────────

interface QueryEditorProps {
  novelId: string | null
}

export default function QueryEditor({ novelId }: QueryEditorProps) {
  const currentQuery    = useSparqlStore((s) => s.currentQuery)
  const isLoading       = useSparqlStore((s) => s.isLoading)
  const error           = useSparqlStore((s) => s.error)
  const setCurrentQuery = useSparqlStore((s) => s.setCurrentQuery)
  const setLoading      = useSparqlStore((s) => s.setLoading)
  const setError        = useSparqlStore((s) => s.setError)
  const setResult       = useSparqlStore((s) => s.setResult)
  const clearResult     = useSparqlStore((s) => s.clearResult)
  const pushHistory     = useSparqlStore((s) => s.pushHistory)

  const mutation            = useSparqlQuery()
  const { data: prefixData } = useSparqlPrefixes()

  const taRef  = useRef<HTMLTextAreaElement>(null)
  const preRef = useRef<HTMLPreElement>(null)

  // Keep syntax-highlight overlay scroll in sync with textarea
  const syncScroll = useCallback(() => {
    if (taRef.current && preRef.current) {
      preRef.current.scrollTop  = taRef.current.scrollTop
      preRef.current.scrollLeft = taRef.current.scrollLeft
    }
  }, [])

  const highlighted = useMemo(() => highlightSparql(currentQuery), [currentQuery])

  const handleRun = useCallback(async () => {
    const q = currentQuery.trim()
    if (!q || isLoading) return
    pushHistory(q)
    setLoading(true)
    setError(null)
    clearResult()
    try {
      const res = await mutation.mutateAsync({ query: q, novel_id: novelId })
      setResult(res)
    } catch (err) {
      setError(_formatSparqlError(err))
    } finally {
      setLoading(false)
    }
  }, [currentQuery, isLoading, novelId, mutation, pushHistory, setLoading, setError, setResult, clearResult])

  const handleKeyDown = useCallback((e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
      e.preventDefault()
      handleRun()
      return
    }
    // Tab → 2 spaces
    if (e.key === 'Tab') {
      e.preventDefault()
      const ta  = e.currentTarget
      const s   = ta.selectionStart
      const end = ta.selectionEnd
      setCurrentQuery(currentQuery.slice(0, s) + '  ' + currentQuery.slice(end))
      requestAnimationFrame(() => { ta.selectionStart = ta.selectionEnd = s + 2 })
    }
  }, [handleRun, currentQuery, setCurrentQuery])

  // Build the read-only prefix header
  const prefixHeader = prefixData
    ? Object.entries(prefixData).map(([p, uri]) => `PREFIX ${p}: <${uri}>`).join('\n')
    : 'PREFIX narr: <http://narrative-ontology.org/narr#>'

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      <style>{HL_CSS}</style>

      {/* ── Toolbar ──────────────────────────────────────────────────────────── */}
      <div style={{
        display: 'flex', alignItems: 'center', gap: '0.5rem',
        padding: '0.5rem 0.75rem',
        borderBottom: '1px solid var(--color-border)',
        background: 'var(--color-bg-surface)',
        flexShrink: 0,
      }}>
        <button
          onClick={handleRun}
          disabled={isLoading || !currentQuery.trim()}
          style={{
            display: 'flex', alignItems: 'center', gap: '0.375rem',
            padding: '0.3rem 0.75rem',
            background: 'var(--color-accent)',
            color: '#fff', border: 'none', borderRadius: '0.375rem',
            fontSize: '0.8125rem', fontWeight: 600,
            cursor: isLoading || !currentQuery.trim() ? 'not-allowed' : 'pointer',
            opacity: !currentQuery.trim() ? 0.5 : 1,
            transition: 'opacity 150ms',
          }}
        >
          {isLoading
            ? <span style={{
                width: '10px', height: '10px', borderRadius: '50%',
                border: '2px solid rgba(255,255,255,0.3)', borderTopColor: '#fff',
                display: 'inline-block', animation: 'sp-spin 0.6s linear infinite',
              }} />
            : '▶'
          }
          {isLoading ? 'Running…' : 'Run Query'}
        </button>

        <span style={{ fontSize: '0.6875rem', color: 'var(--color-text-muted)' }}>
          or Ctrl+Enter
        </span>

        <div style={{ flex: 1 }} />

        <button
          onClick={() => { setCurrentQuery(''); clearResult(); setError(null) }}
          style={TOOL_BTN}
        >
          Clear
        </button>
        <button
          onClick={() => navigator.clipboard.writeText(currentQuery)}
          style={TOOL_BTN}
        >
          Copy
        </button>
      </div>

      {/* ── Prefix header (read-only) ─────────────────────────────────────────── */}
      <div style={{
        padding: '0.375rem 0.75rem',
        borderBottom: '1px solid var(--color-border-subtle)',
        background: 'var(--color-bg-elevated)',
        flexShrink: 0,
      }}>
        <div style={{
          fontSize: '0.5625rem', fontWeight: 600, letterSpacing: '0.09em',
          color: 'var(--color-text-muted)', textTransform: 'uppercase',
          marginBottom: '0.2rem',
        }}>
          Auto-included prefixes
        </div>
        <pre style={{
          ...MONO,
          padding: 0,
          fontSize: '0.6875rem',
          lineHeight: 1.5,
          color: 'var(--color-text-muted)',
          margin: 0,
          overflow: 'hidden',
        }}
          dangerouslySetInnerHTML={{ __html: highlightSparql(prefixHeader) }}
        />
      </div>

      {/* ── Editor area with highlight overlay ───────────────────────────────── */}
      <div style={{
        flex: 1,
        overflow: 'hidden',
        position: 'relative',
        background: 'var(--color-bg-canvas)',
      }}>
        {/* Highlight pre — pointer events disabled, scroll follows textarea */}
        <pre
          ref={preRef}
          aria-hidden
          style={{
            ...MONO,
            position: 'absolute', inset: 0,
            overflow: 'hidden',
            pointerEvents: 'none',
            color: 'var(--color-text-primary)',
            background: 'transparent',
            zIndex: 1,
          }}
          dangerouslySetInnerHTML={{ __html: highlighted + '\u200b' /* zero-width space prevents scroll jump */ }}
        />

        {/* Editable textarea — transparent text so highlight shows through */}
        <textarea
          ref={taRef}
          value={currentQuery}
          onChange={(e) => { setCurrentQuery(e.target.value); syncScroll() }}
          onScroll={syncScroll}
          onKeyDown={handleKeyDown}
          spellCheck={false}
          autoCapitalize="none"
          style={{
            ...MONO,
            position: 'absolute', inset: 0,
            width: '100%', height: '100%',
            background: 'transparent',
            color: 'transparent',
            caretColor: 'var(--color-text-primary)',
            resize: 'none',
            border: 'none', outline: 'none',
            zIndex: 2,
          }}
        />
      </div>

      {/* ── Error banner ─────────────────────────────────────────────────────── */}
      {error && (
        <div style={{
          padding: '0.5rem 0.75rem',
          flexShrink: 0,
          background: 'rgba(208,80,80,0.08)',
          borderTop: '1px solid rgba(208,80,80,0.25)',
          display: 'flex',
          gap: '0.5rem',
          alignItems: 'flex-start',
        }}>
          <span style={{ color: '#d07070', fontSize: '0.875rem', flexShrink: 0, lineHeight: 1.5, fontWeight: 700 }}>✕</span>
          <span style={{
            color: '#d07070',
            fontSize: '0.75rem',
            fontFamily: 'var(--font-sans)',
            lineHeight: 1.6,
            whiteSpace: 'pre-wrap',
            wordBreak: 'break-word',
          }}>
            {error}
          </span>
        </div>
      )}
    </div>
  )
}

// ── Mini styles ───────────────────────────────────────────────────────────────

const TOOL_BTN: React.CSSProperties = {
  padding: '0.25rem 0.5rem',
  background: 'none',
  border: '1px solid var(--color-border)',
  borderRadius: '0.25rem',
  fontSize: '0.6875rem',
  color: 'var(--color-text-muted)',
  cursor: 'pointer',
}
