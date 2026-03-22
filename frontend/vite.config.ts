/**
 * Vite configuration for NarrativeGraph frontend.
 *
 * Key settings:
 *  - React plugin with Fast Refresh
 *  - Tailwind CSS v4 via @tailwindcss/vite (no postcss.config or tailwind.config needed)
 *  - Path alias: @/ → src/
 *  - Dev server proxy: /api → FastAPI backend (avoids CORS issues in development)
 *  - Build output: dist/ (consumed by the backend's static file middleware in production)
 */
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import path from 'path'

export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
  ],

  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },

  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
      '/health': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },

  build: {
    outDir: 'dist',
    sourcemap: true,
  },
})
