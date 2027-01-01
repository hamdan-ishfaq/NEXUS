import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Where the dev server sends API calls.
const api = process.env.API_URL || 'http://localhost:8002'

export default defineConfig({
  plugins: [react()],
  esbuild: { jsx: 'automatic' },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.js'],
    exclude: ['e2e/**', 'node_modules/**'],
  },
  server: {
    proxy: {
      '/api':      api,
      '/auth':     api,
      '/webhook':  api,
      '/health':   api,
      '/mcp':      api,
    }
  }
})
