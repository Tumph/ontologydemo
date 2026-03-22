/**
 * Application entry point.
 *
 * Mounts the React tree into the #root element created in index.html.
 * React 18's `createRoot` is used for concurrent rendering.
 */

import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'

const rootElement = document.getElementById('root')
if (!rootElement) {
  throw new Error('Root element #root not found in index.html')
}

createRoot(rootElement).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
