/**
 * Placeholder — development scaffold for unimplemented components.
 *
 * Renders a styled card showing:
 *   - Component name
 *   - Which Zustand stores it reads/writes
 *   - Optional description of its intended behaviour
 *   - Optional live props for quick inspection
 *
 * Usage:
 *   <Placeholder
 *     name="FilterPanel"
 *     stores={['graphStore']}
 *     description="Node group + edge type checkboxes, chapter range slider, importance threshold"
 *     props={{ filteredNodes: nodes.length }}
 *   />
 *
 * Delete this file once all feature components are implemented.
 */

interface PlaceholderProps {
  name: string
  stores?: string[]
  description?: string
  props?: Record<string, unknown>
  className?: string
}

export function Placeholder({ name, stores = [], description, props, className = '' }: PlaceholderProps) {
  return (
    <div
      className={className}
      style={{
        display: 'flex',
        flexDirection: 'column',
        gap: '0.5rem',
        padding: '1rem',
        border: '1px dashed #30363d',
        borderRadius: '0.5rem',
        background: '#161b22',
        fontFamily: 'var(--font-mono)',
        fontSize: '0.75rem',
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
        <span
          style={{
            background: '#1f4a7a',
            color: '#79c0ff',
            padding: '0.125rem 0.5rem',
            borderRadius: '0.25rem',
            fontWeight: 600,
          }}
        >
          {name}
        </span>
        {stores.length > 0 && (
          <span style={{ color: '#8b949e' }}>
            ← {stores.join(', ')}
          </span>
        )}
      </div>

      {description && (
        <p style={{ color: '#8b949e', fontSize: '0.6875rem', margin: 0, fontFamily: 'var(--font-sans)' }}>
          {description}
        </p>
      )}

      {props && Object.keys(props).length > 0 && (
        <pre
          style={{
            margin: 0,
            padding: '0.5rem',
            background: '#0d1117',
            borderRadius: '0.25rem',
            color: '#3fb950',
            fontSize: '0.6875rem',
            overflowX: 'auto',
          }}
        >
          {JSON.stringify(props, null, 2)}
        </pre>
      )}
    </div>
  )
}

export default Placeholder
